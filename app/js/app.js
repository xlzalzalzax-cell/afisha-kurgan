/* Экран афиши: маршрутизация, список, карточки, шторки, PWA-обвязка.
   Разделы файла: аналитика · избранное · кабинет · календарь · список и фильтры ·
   карта · шторки · профиль · push · синхронизация · друзья · диалоги · маршруты. */
(function () {
  'use strict';

  const S = window.AfishaStore;
  const $ = (sel, el = document) => el.querySelector(sel);
  const $$ = (sel, el = document) => Array.from(el.querySelectorAll(sel));

  const state = {
    view: 'map',
    filters: [],
    radiusKm: 0.5,
    dateFrom: null,
    dateTo: null,
    venueIds: [],
    priceMin: null,
    priceMax: null,
    tag: null,
    placeKind: null,
    mapMode: 'venues',
    query: '',
    sort: 'date',
    userPos: null,
    now: new Date(),
    lastTrigger: null,
  };

  const el = {
    filters: $('#filters'),
    tags: $('#tags'),
    places: $('#places'),
    sorts: $('#sorts'),
    sortSelect: $('#sort-select'),
    radius: $('#radius'),
    collections: $('#collections'),
    list: $('#event-list'),
    mapPane: $('#pane-map'),
    listPane: $('#pane-list'),
    calendarPane: $('#pane-calendar'),
    calendar: $('#calendar'),
    profilePane: $('#pane-profile'),
    profile: $('#profile'),
    tabs: $$('.tab'),
    searchBar: $('#search-bar'),
    searchInput: $('#search-input'),
    btnSearch: $('#btn-search'),
    btnGeo: $('#btn-geo'),
    btnPins: $('#btn-pins'),
    btnInstall: $('#btn-install'),
    backdrop: $('#sheet-backdrop'),
    sheet: $('#sheet'),
    sheetContent: $('#sheet-content'),
    sheetClose: $('#sheet-close'),
    sheetGrab: $('#sheet-grab'),
    footer: $('#sheet-footer'),
    toast: $('#toast'),
    offline: $('#offline-bar'),
    brandSub: $('#brand-sub'),
  };

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  /* ── Аналитика: только агрегаты, без cookies ─────────── */
  const trackedViews = new Set();

  function track(kind, id) {
    if (!id) return;
    if (kind === 'view') {
      if (trackedViews.has(id)) return;
      trackedViews.add(id);
    }
    try {
      const body = JSON.stringify({ id, kind });
      if (navigator.sendBeacon) {
        navigator.sendBeacon('/api/track', new Blob([body], { type: 'application/json' }));
      } else {
        fetch('/api/track', { method: 'POST', body, keepalive: true, headers: { 'Content-Type': 'application/json' } }).catch(() => {});
      }
    } catch (_) { /* нет сети — не мешаем пользователю */ }
  }

  /* ── Избранное (живёт в браузере, без аккаунта) ──────── */
  const FAV_KEY = 'afisha-favorites';

  function loadFavs() {
    try { return new Set(JSON.parse(localStorage.getItem(FAV_KEY) || '[]')); } catch (_) { return new Set(); }
  }

  function saveFavs() {
    try { localStorage.setItem(FAV_KEY, JSON.stringify([...FAVS])); } catch (_) { /* приватный режим */ }
  }

  let FAVS = loadFavs();

  function toggleFav(id) {
    if (FAVS.has(id)) FAVS.delete(id); else FAVS.add(id);
    saveFavs();
    renderCollections();
    scheduleSync();
    return FAVS.has(id);
  }

  /* ── Личный кабинет: избранное, «иду», история ───────── */
  const GOING_KEY = 'afisha-going';
  const HISTORY_KEY = 'afisha-history';
  const PROFILE_KEY = 'afisha-profile';
  const FRIENDS_KEY = 'afisha-friends';

  const readSet = (key) => {
    try { return new Set(JSON.parse(localStorage.getItem(key) || '[]')); } catch (_) { return new Set(); }
  };
  const writeSet = (key, set) => {
    try { localStorage.setItem(key, JSON.stringify([...set])); } catch (_) { /* приватный режим */ }
  };
  const readList = (key) => {
    try { const v = JSON.parse(localStorage.getItem(key) || '[]'); return Array.isArray(v) ? v : []; } catch (_) { return []; }
  };

  let GOING = readSet(GOING_KEY);
  let HISTORY = readList(HISTORY_KEY);
  let FRIENDS = readSet(FRIENDS_KEY);
  let friendsCache = new Map();

  function profileName() {
    try { return (JSON.parse(localStorage.getItem(PROFILE_KEY) || '{}').name) || ''; } catch (_) { return ''; }
  }

  function setProfileName(name) {
    try { localStorage.setItem(PROFILE_KEY, JSON.stringify({ name })); } catch (_) { /* noop */ }
  }

  function rememberView(id) {
    HISTORY = [id, ...HISTORY.filter((x) => x !== id)].slice(0, 30);
    try { localStorage.setItem(HISTORY_KEY, JSON.stringify(HISTORY)); } catch (_) { /* noop */ }
  }

  function toggleGoing(id) {
    if (GOING.has(id)) GOING.delete(id); else GOING.add(id);
    writeSet(GOING_KEY, GOING);
    renderProfile();
    ensureSyncCode().then(() => scheduleSync()).catch(() => {});
    syncPushEvents();
    return GOING.has(id);
  }

  /* ── Календарь: файл .ics для любого события ─────────── */
  function icsFor(e) {
    const start = new Date(e.date_start);
    const end = new Date(start.getTime() + 2 * 3600 * 1000);
    const fmt = (d) => d.toISOString().replace(/[-:]/g, '').split('.')[0] + 'Z';
    const venue = S.eventVenue(e);
    const lines = [
      'BEGIN:VCALENDAR',
      'VERSION:2.0',
      'PRODID:-//Afisha Kurgan//RU',
      'BEGIN:VEVENT',
      `UID:${e.id}@afisha-kurgan`,
      `DTSTAMP:${fmt(new Date())}`,
      `DTSTART:${fmt(start)}`,
      `DTEND:${fmt(end)}`,
      `SUMMARY:${e.title.replace(/[,;\\]/g, ' ')}`,
      `LOCATION:${(venue ? venue.address : '').replace(/[,;\\]/g, ' ')}`,
      `DESCRIPTION:${(e.description || '').slice(0, 300).replace(/[,;\\]/g, ' ').replace(/\n/g, ' ')}`,
      `URL:${(e.ticket_url || e.source_url || '').replace(/[,;]/g, '')}`,
      'BEGIN:VALARM',
      'TRIGGER:-P1D',
      'ACTION:DISPLAY',
      'DESCRIPTION:Напоминание об афише',
      'END:VALARM',
      'END:VEVENT',
      'END:VCALENDAR',
    ];
    return lines.join('\r\n');
  }

  function downloadICS(e) {
    const blob = new Blob([icsFor(e)], { type: 'text/calendar;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${e.title.replace(/[^\wа-яё\- ]/gi, '').slice(0, 40).trim() || 'event'}.ics`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    toast('Файл календаря скачан');
  }

  const ICON = {
    clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"></circle><path d="M12 7v5l3 2"></path></svg>',
    pin: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 21s7-6.1 7-11a7 7 0 1 0-14 0c0 4.9 7 11 7 11Z"></path><circle cx="12" cy="10" r="2.4"></circle></svg>',
    route: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="19" r="2.4"></circle><circle cx="18" cy="5" r="2.4"></circle><path d="M8.2 17.4 15.8 6.8"></path></svg>',
    ticket: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 9V7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2a3 3 0 0 0 0 6v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a3 3 0 0 0 0-6Z"></path><path d="M13 5v14" stroke-dasharray="2 3"></path></svg>',
    share: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"></path><path d="m8 7 4-4 4 4"></path><path d="M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6"></path></svg>',
    phone: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M5 4h3.2l1.6 4-2 1.4a12 12 0 0 0 6.8 6.8l1.4-2 4 1.6V19a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2Z"></path></svg>',
    globe: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"></circle><path d="M3 12h18"></path><path d="M12 3a15 15 0 0 1 0 18a15 15 0 0 1 0-18Z"></path></svg>',
    calendar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="2.5"></rect><path d="M8 3v4M16 3v4M3 10h18"></path></svg>',
    heart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20s-7-4.4-7-9.3A4 4 0 0 1 12 7a4 4 0 0 1 7 3.7C19 15.6 12 20 12 20Z"></path></svg>',
    heartFilled: '<svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path d="M12 20s-7-4.4-7-9.3A4 4 0 0 1 12 7a4 4 0 0 1 7 3.7C19 15.6 12 20 12 20Z"></path></svg>',
    flag: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M6 21V4"></path><path d="M6 4h11l-2.6 3.6L17 11H6"></path></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7"></path></svg>',
  };

  /* ── Рендер списка и фильтров ─────────────────────────── */

  const eventHasTag = (e, tag) => (e.genres || []).includes(tag) || (e.tags || []).includes(tag);

  function currentEvents() {
    const list = S.selectEvents({ filters: state.filters, radiusKm: state.radiusKm, query: state.query, now: state.now, userPos: state.userPos, dateFrom: state.dateFrom, dateTo: state.dateTo, venueIds: state.venueIds, priceMin: state.priceMin, priceMax: state.priceMax })
      .filter((e) => !state.tag || eventHasTag(e, state.tag))
      .filter((e) => matchesPlace(e, state.placeKind));
    if (state.sort === 'popularity') {
      return list.slice().sort((a, b) => (goingCounts[b.id] || 0) - (goingCounts[a.id] || 0)
        || a.date_start.localeCompare(b.date_start));
    }
    if (state.sort === 'title') {
      return list.slice().sort((a, b) => a.title.localeCompare(b.title, 'ru')
        || a.date_start.localeCompare(b.date_start));
    }
    return S.sortEvents(list, state.sort, state.userPos);
  }

  function countsForMap() {
    const list = S.selectEvents({ filters: state.filters, radiusKm: state.radiusKm, query: state.query, now: state.now, userPos: state.userPos, dateFrom: state.dateFrom, dateTo: state.dateTo, venueIds: state.venueIds, priceMin: state.priceMin, priceMax: state.priceMax })
      .filter((e) => !state.tag || eventHasTag(e, state.tag))
      .filter((e) => matchesPlace(e, state.placeKind));
    const counts = new Map();
    for (const e of list) counts.set(e.venue_id, (counts.get(e.venue_id) || 0) + 1);
    return counts;
  }

  const PLACE_GROUPS = [
    { id: 'theatre', label: 'Театры', kinds: ['theatre', 'puppet_theatre'] },
    { id: 'museum', label: 'Музеи', kinds: ['museum'] },
    { id: 'bar', label: 'Бары', kinds: ['bar'] },
    { id: 'karaoke', label: 'Караоке', kinds: ['karaoke'] },
    { id: 'entertainment', label: 'Развлечения', kinds: ['entertainment'] },
    { id: 'concert', label: 'Концертные залы', kinds: ['concert_hall'] },
    { id: 'house', label: 'ДК и центры', kinds: ['culture_house', 'culture_center', 'folk_house'] },
    { id: 'sport', label: 'Спорткомплексы', kinds: ['sport_palace'] },
    { id: 'cinema', label: 'Кино', kinds: ['cinema'] },
    { id: 'square', label: 'Площади', kinds: ['square'] },
  ];

  const eventPlaceKind = (e) => (S.eventVenue(e) || {}).kind || '';

  function matchesPlace(e, groupId) {
    if (!groupId) return true;
    const group = PLACE_GROUPS.find((g) => g.id === groupId);
    return !!group && group.kinds.includes(eventPlaceKind(e));
  }

  const TAG_FILTERS = [    { id: 'Спектакль', label: 'Спектакль' },
    { id: 'Драма', label: 'Драма' },
    { id: 'Комедия', label: 'Комедия' },
    { id: 'Мюзикл', label: 'Мюзикл' },
    { id: 'Концерт', label: 'Концерт' },
    { id: 'Кино', label: 'Кино' },
    { id: 'Фестиваль', label: 'Фестиваль' },
    { id: 'Корпоратив', label: 'Корпоратив' },
    { id: 'Балет', label: 'Балет' },
    { id: 'Музыка', label: 'Музыка' },
    { id: 'Сказка', label: 'Сказка' },
    { id: 'Новый год', label: 'Новый год' },
    { id: 'Приключения', label: 'Приключения' },
    { id: 'Юмор', label: 'Юмор' },
    { id: 'Детям', label: 'Детям' },
    { id: 'Пушкинская карта', label: 'Пушкинская карта' },
    { id: 'Премьера', label: 'Премьера' },
    { id: 'Лекция', label: 'Лекция' },
    { id: 'Экскурсия', label: 'Экскурсия' },
    { id: 'Выставка', label: 'Выставка' },
    { id: 'Мастер-класс', label: 'Мастер-класс' },
  ];

  function tagCounts() {
    const base = S.selectEvents({ filters: state.filters, radiusKm: state.radiusKm, query: state.query, now: state.now, userPos: state.userPos, dateFrom: state.dateFrom, dateTo: state.dateTo, venueIds: state.venueIds, priceMin: state.priceMin, priceMax: state.priceMax });
    const counts = new Map();
    for (const t of TAG_FILTERS) {
      const n = base.filter((e) => eventHasTag(e, t.id)).length;
      if (n > 0) counts.set(t.id, n);
    }
    return counts;
  }

  function countFor(active) {
    return S.selectEvents({
      filters: active,
      radiusKm: state.radiusKm,
      query: state.query,
      now: state.now,
      userPos: state.userPos,
      dateFrom: state.dateFrom,
      dateTo: state.dateTo,
      venueIds: state.venueIds,
      priceMin: state.priceMin,
      priceMax: state.priceMax,
    }).length;
  }

  const shortDay = (iso) => {
    const [y, m, d] = iso.split('-').map(Number);
    return `${d} ${S.MONTHS[m - 1]}`;
  };

  function renderChips() {
    const active = state.filters;
    const filterChips = S.FILTERS.map((f) => {
      if (f.id === 'all') {
        return `<button class="chip" type="button" data-filter="all"
          aria-pressed="${active.length === 0}">${esc(f.label)}<span class="count">${countFor([])}</span></button>`;
      }
      // счётчик учитывает остальные выбранные фильтры — видно, что даст нажатие
      const next = active.includes(f.id) ? active : [...active, f.id];
      const n = countFor(next);
      const isOn = active.includes(f.id);
      return `<button class="chip" type="button" data-filter="${f.id}"
        aria-pressed="${isOn}">${esc(f.label)}<span class="count">${n}</span>${isOn
          ? `<span class="chip-x" role="button" aria-label="Убрать фильтр" data-clear-filter="${f.id}">×</span>`
          : ''}</button>`;
    }).join('');

    const nearActive = active.includes('near');
    if (el.radius) {
      el.radius.hidden = !nearActive;
      el.radius.innerHTML = nearActive
        ? `<span class="radius-label">Радиус</span>${RADII.map((r) => `
            <button class="chip chip--small${state.radiusKm === r ? ' is-on' : ''}" type="button"
              data-radius="${r}" aria-pressed="${state.radiusKm === r}">${r} км</button>`).join('')}`
        : '';
    }

    // метки: жанры и особенности событий
    const counts2 = tagCounts();
    const tagChips = TAG_FILTERS.filter((t) => counts2.has(t.id)).map((t) => {
      const n = counts2.get(t.id);
      return `<button class="chip chip--tag" type="button" data-tag="${esc(t.id)}"
        aria-pressed="${state.tag === t.id}">${esc(t.label)}<span class="count">${n}</span></button>`;
    }).join('');

    el.filters.innerHTML = filterChips;
    if (el.tags) el.tags.innerHTML = tagChips;
  }

  function thumbHTML(e) {
    const v = S.eventVenue(e);
    const accent = (v && v.accent) || '#3f4bc8';
    const initials = esc(e.title.replace(/[«»"']/g, '').slice(0, 26));
    const img = e.image_url
      ? `<img src="${esc(e.image_url)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer"
             onload="this.parentElement.classList.toggle('thumb--square', this.naturalHeight < this.naturalWidth * 1.15)"
             onerror="this.remove()">`
      : '';
    return `<div class="thumb" style="background:linear-gradient(150deg, ${accent}, #10131f)">
      ${img}<span class="thumb__fallback">${initials}</span>
    </div>`;
  }

  function cardHTML(e, opts = {}) {
    const tagList = [(e.genres || [])[0], ...(e.tags || [])].filter(Boolean).slice(0, 2);
    const tags = tagList.map((t) => {
      const cls = t === 'Бесплатно' ? 'tag tag--ok' : t === 'Премьера' ? 'tag tag--warm' : 'tag';
      return `<span class="${cls}">${esc(t)}</span>`;
    }).join('');
    const known = e.is_free || e.price_min != null;
    const priceCls = e.is_free ? 'price price--free' : known ? 'price' : 'price price--unknown';
    const venue = S.eventVenue(e);
    const accent = (venue && venue.accent) || '#3f4bc8';
    const dist = state.userPos ? S.fmtDistance(S.distanceKm(state.userPos, venue)) : '';
    const period = S.periodLabel(e, state.now);
    const span = S.eventRange(e);
    const when = period || (opts.showDate ? (span || S.fmtDayShort(e.date_start)) : '');
    const timeLabel = when ? `${when} · ${S.eventTime(e)}` : S.eventTime(e);
    const desc = (e.description || '').trim();
    return `<button class="card" type="button" data-event="${esc(e.id)}" aria-label="${esc(e.title)}">
      ${thumbHTML(e)}
      <div class="card__body">
        <div class="card__title">${esc(e.title)}</div>
        <div class="card__meta">
          <b>${esc(timeLabel)}</b>
          <span><i class="venue-dot" style="--dot:${esc(accent)}"></i>${esc(S.venueName(e))}</span>
          ${dist ? `<span>${esc(dist)}</span>` : ''}
        </div>
        ${desc ? `<div class="card__desc">${esc(desc)}</div>` : ''}
        <span class="${priceCls}">${esc(S.priceLabel(e))}</span>
        <div class="tagline">${tags}</div>
      </div>
    </button>`;
  }

  function productCardHTML(e) {
    const venue = S.eventVenue(e);
    const accent = (venue && venue.accent) || '#3f4bc8';
    const img = e.image_url
      ? `<img src="${esc(e.image_url)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer"
             onload="this.parentElement.classList.toggle('pcard__poster--square', this.naturalHeight < this.naturalWidth * 1.15)"
             onerror="this.remove()">`
      : '';
    const when = S.periodLabel(e, state.now) || S.fmtDayShort(e.date_start);
    const price = e.is_free ? 'Бесплатно'
      : e.price_min != null ? `от ${e.price_min} ₽`
        : (e.ticket_url ? 'Цена на сайте' : '');
    const priceClass = price === 'Цена на сайте' ? ' pcard__price--unknown' : '';
    const parts = S.parts(e.date_start);
    const dateBadge = `${parts.d} ${S.MONTHS[parts.m - 1].slice(0, 3)}`;
    return `<div class="pcard" role="button" tabindex="0" data-event="${esc(e.id)}" aria-label="${esc(e.title)}">
      <span class="pcard__poster" style="background:linear-gradient(150deg, ${esc(accent)}, #10131f)">
        ${img}<span class="pcard__fallback">${esc(e.title.trim().slice(0, 2))}</span>
        <span class="pcard__date">${esc(dateBadge)}</span>
        <span class="pcard__fav" data-fav="${esc(e.id)}" aria-pressed="${FAVS.has(e.id)}" aria-label="В избранное">${ICON.flag}</span>
      </span>
      <span class="pcard__body">
        <span class="pcard__title">${esc(e.title)}</span>
        <span class="pcard__meta">${esc(when)} · ${esc(S.eventTime(e))}</span>
        <span class="pcard__meta pcard__meta--venue">${esc(S.venueName(e))}</span>
        ${price ? `<span class="pcard__price${priceClass}">${esc(price)}</span>` : ''}
      </span>
    </div>`;
  }

  function activeFilterCount() {
    let n = state.filters.length;
    if (state.tag) n += 1;
    if (state.placeKind) n += 1;
    if (state.dateFrom || state.dateTo) n += 1;
    if (state.priceMin != null || state.priceMax != null) n += 1;
    if (state.venueIds && state.venueIds.length) n += 1;
    return n;
  }

  function renderToolbar() {
    const badge = document.querySelector('#filter-count');
    if (badge) {
      const n = activeFilterCount();
      badge.textContent = n;
      badge.hidden = n === 0;
    }
    const views = document.querySelector('#toolbar-views');
    if (views) views.hidden = state.view !== 'list';
    document.querySelectorAll('[data-list-mode]').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.listMode === state.listMode);
      btn.setAttribute('aria-pressed', String(btn.dataset.listMode === state.listMode));
    });
  }

  function closeFilterPanel() {
    const panel = document.querySelector('#filter-panel');
    const btn = document.querySelector('#btn-filters');
    if (panel) panel.hidden = true;
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }

  function sizeGridCards() {
    if (!el.list) return;
    if (state.listMode !== 'grid') {
      el.list.style.removeProperty('--pcard-h');
      return;
    }
    const content = el.list.clientWidth - 32;
    if (content <= 0) return;
    const column = (content - 16) / 3;
    el.list.style.setProperty('--pcard-h', `${Math.round(column * 1.25 + 118)}px`);
  }

  function renderList() {
    const events = currentEvents();
    el.list.classList.toggle('is-grid', state.listMode === 'grid');
    if (!events.length) {
      el.list.innerHTML = emptyHTML();
      return;
    }
    const card = (e, opts) => (state.listMode === 'grid' ? productCardHTML(e) : cardHTML(e, opts));

    const dayRestricted = state.filters.includes('today') || state.filters.includes('weekend');
    const singleDay = state.dateFrom && state.dateTo && state.dateFrom === state.dateTo;
    const groupOpts = {
      expandPeriods: !dayRestricted && !singleDay,
      from: state.dateFrom,
      to: state.dateTo,
    };
    if (state.listMode === 'grid') {
      if (state.sort === 'date') {
        el.list.innerHTML = S.groupByDay(events, state.now, groupOpts).map((g) => `
          <div class="day-head">
            <h2>${esc(g.date)}</h2><span>${esc(g.label)}</span>
            <em>${g.items.length} ${esc(S.plural(g.items.length, 'событие', 'события', 'событий'))}</em>
          </div>
          ${g.items.map((x) => productCardHTML(x)).join('')}`).join('');
      } else {
        el.list.innerHTML = events.map((e) => productCardHTML(e)).join('');
      }
      sizeGridCards();
      return;
    }

    // по площадке — группы с названием и адресом
    if (state.sort === 'venue') {
      const groups = [];
      const index = new Map();
      for (const e of events) {
        if (!index.has(e.venue_id)) {
          const v = S.eventVenue(e);
          const g = { name: v ? v.name : 'Площадка', addr: v ? v.address : '', items: [] };
          index.set(e.venue_id, g);
          groups.push(g);
        }
        index.get(e.venue_id).items.push(e);
      }
      el.list.innerHTML = groups.map((g) => `
        <section class="day-group">
          <header class="day-head">
            <h2>${esc(g.name)}</h2><span>${esc(g.addr)}</span>
            <em>${g.items.length}</em>
          </header>
          ${g.items.map((e) => card(e, { showDate: true })).join('')}
        </section>`).join('');
      return;
    }

    // по цене / популярности / названию — единый список
    if (state.sort === 'price' || state.sort === 'popularity' || state.sort === 'title') {
      const meta = state.sort === 'price' ? ['По цене', 'сначала дешёвые']
        : state.sort === 'popularity' ? ['Популярное', 'сначала то, куда чаще идут']
          : ['По названию', 'по алфавиту'];
      el.list.innerHTML = `<section class="day-group">
        <header class="day-head"><h2>${meta[0]}</h2><span>${meta[1]}</span><em>${events.length}</em></header>
        ${events.map((e) => card(e, { showDate: true })).join('')}
      </section>`;
      return;
    }

    const groups = S.groupByDay(events, state.now, groupOpts);
    el.list.innerHTML = groups.map((g) => `
      <section class="day-group">
        <header class="day-head">
          <h2>${esc(g.date)}</h2><span>${esc(g.label)}</span>
          <em>${g.items.length} ${esc(S.plural(g.items.length, 'событие', 'события', 'событий'))}</em>
        </header>
        ${g.items.map((e) => card(e)).join('')}
      </section>`).join('');
  }

  const APP_BUILD = (document.querySelector('meta[name="afisha-build"]') || {}).content || '';

  const LIST_MODE_KEY = 'afisha-list-mode';
  state.listMode = 'rows';
  try { state.listMode = localStorage.getItem(LIST_MODE_KEY) === 'grid' ? 'grid' : 'rows'; } catch (_) { /* noop */ }

  const RADII = [0.5, 1, 2, 5];

  const MAX_PRICE = S.maxPrice();
  const PRICE_CAP = 10000; // больше этой суммы выбрать нельзя

  const radiusLabel = (km) => (km < 1 ? `${Math.round(km * 1000)} м` : `${km} км`);

  function renderMenu() {
    if (!el.sorts) return;
    const dateLabel = state.dateFrom
      ? shortDay(state.dateFrom) + (state.dateTo && state.dateTo !== state.dateFrom ? ` – ${shortDay(state.dateTo)}` : '')
      : 'По дате';

    const venueLabel = state.venueIds.length
      ? (state.venueIds.length === 1
        ? ((S.venueById(state.venueIds[0]) || {}).short_name || 'Площадка')
        : `Площадки · ${state.venueIds.length}`)
      : 'По площадке';

    const priceLabel = state.priceMin != null || state.priceMax != null
      ? (state.priceMin != null && state.priceMax != null
        ? `${state.priceMin}–${state.priceMax} ₽`
        : state.priceMin != null ? `от ${state.priceMin} ₽` : `до ${state.priceMax} ₽`)
      : 'По цене';

    const radius = state.userPos || state.filters.includes('near')
      ? `Радиус · ${radiusLabel(state.radiusKm)}`
      : 'Радиус';

    // на карте площадка не нужна — там её место занимает радиус
    const middle = state.view === 'map'
      ? { key: 'radius', label: radius, on: state.filters.includes('near') }
      : { key: 'venue', label: venueLabel, on: state.venueIds.length > 0 };

    const items = [
      { key: 'date', label: dateLabel, on: !!(state.dateFrom || state.dateTo) },
      middle,
      { key: 'price', label: priceLabel, on: state.priceMin != null || state.priceMax != null },
    ];

    el.sorts.innerHTML = items.map((item) => `
      <button class="sort${item.on ? ' is-active' : ''}" type="button" data-menu="${item.key}"
        aria-pressed="${item.on}">${esc(item.label)}${item.on
          ? `<span class="chip-x" role="button" aria-label="Убрать фильтр" data-clear-menu="${item.key}">×</span>`
          : ''}</button>`).join('');
  }

  /* ── Календарь месяца ────────────────────────────────── */

  let calCursor = new Date(new Date().getFullYear(), new Date().getMonth(), 1);

  const MONTHS_NOM = ['Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
    'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь'];

  const monthName = (d) => `${MONTHS_NOM[d.getMonth()]} ${d.getFullYear()}`;
  const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

  let calMode = 'month';
  try { calMode = localStorage.getItem('afisha-cal-mode') === 'week' ? 'week' : 'month'; } catch (_) { /* noop */ }
  if (calMode === 'week') calCursor = weekStart(new Date());

  const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
  const weekStart = (d) => {
    const x = new Date(d);
    x.setDate(x.getDate() - ((x.getDay() + 6) % 7));
    x.setHours(0, 0, 0, 0);
    return x;
  };
  const weekLabel = (start) => {
    const end = addDays(start, 6);
    if (start.getMonth() === end.getMonth()) {
      return `${start.getDate()}–${end.getDate()} ${S.MONTHS[end.getMonth()]} ${end.getFullYear()}`;
    }
    if (start.getFullYear() === end.getFullYear()) {
      return `${start.getDate()} ${S.MONTHS[start.getMonth()]} – ${end.getDate()} ${S.MONTHS[end.getMonth()]} ${end.getFullYear()}`;
    }
    return `${start.getDate()} ${S.MONTHS[start.getMonth()]} ${start.getFullYear()} – ${end.getDate()} ${S.MONTHS[end.getMonth()]} ${end.getFullYear()}`;
  };
  const calendarSwitch = () => `<div class="cal__switch" role="group" aria-label="Вид календаря">
    <button type="button" data-cal-mode="month" class="${calMode === 'month' ? 'is-active' : ''}" aria-pressed="${calMode === 'month'}">Месяц</button>
    <button type="button" data-cal-mode="week" class="${calMode === 'week' ? 'is-active' : ''}" aria-pressed="${calMode === 'week'}">Неделя</button>
  </div>`;

  function eventsByDay() {
    const map = new Map();
    for (const e of S.selectEvents({ filters: state.filters, radiusKm: state.radiusKm, query: state.query, now: state.now, userPos: state.userPos, dateFrom: state.dateFrom, dateTo: state.dateTo, venueIds: state.venueIds, priceMin: state.priceMin, priceMax: state.priceMax })) {
      if (state.tag && !eventHasTag(e, state.tag)) continue;
      for (const key of S.occurrenceDays(e)) {
        if (!map.has(key)) map.set(key, []);
        map.get(key).push(e);
      }
    }
    for (const list of map.values()) list.sort((a, b) => a.date_start.localeCompare(b.date_start));
    return map;
  }

  function renderCalendarWeek(byDay) {
    const start = weekStart(calCursor);
    const todayKey = dayKey(state.now);
    const ids = new Set();
    const days = [];
    for (let i = 0; i < 7; i++) {
      const date = addDays(start, i);
      const key = dayKey(date);
      const list = byDay.get(key) || [];
      for (const item of list) ids.add(item.id);
      days.push({ date, key, list });
    }
    const body = days.map(({ date, key, list }) => `
      <section class="cal-week__day${key === todayKey ? ' is-today' : ''}">
        <button class="cal-week__date" type="button" data-day="${key}" ${list.length ? '' : 'disabled'}>
          <b>${date.getDate()}</b>
          <span>${esc(S.WEEKDAYS_FULL[date.getDay()])}</span>
          <em>${list.length || ''}</em>
        </button>
        <div class="cal-week__events">
          ${list.length ? list.map((e) => `
            <button class="cal-week__event" type="button" data-event="${esc(e.id)}">
              <b>${esc(S.eventTime(e))}</b>
              <span>${esc(e.title)}</span>
              <i>${esc(S.venueName(e))}</i>
            </button>`).join('') : '<p class="cal-week__empty">нет событий</p>'}
        </div>
      </section>`).join('');

    el.calendar.innerHTML = `
      ${calendarSwitch()}
      <header class="cal__head">
        <button class="cal__nav" type="button" data-cal="-1" aria-label="Предыдущая неделя">‹</button>
        <div class="cal__title">
          <b>${esc(weekLabel(start))}</b>
          <span>${ids.size ? ids.size + ' ' + S.plural(ids.size, 'событие', 'события', 'событий') : 'событий нет'}</span>
        </div>
        <button class="cal__nav" type="button" data-cal="1" aria-label="Следующая неделя">›</button>
      </header>
      <div class="cal-week">${body}</div>`;
  }

  function renderCalendar() {
    if (!el.calendar) return;
    const byDay = eventsByDay();
    if (calMode === 'week') { renderCalendarWeek(byDay); return; }
    const year = calCursor.getFullYear();
    const month = calCursor.getMonth();
    const first = new Date(year, month, 1);
    const offset = (first.getDay() + 6) % 7; // неделя с понедельника
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    const todayKey = dayKey(state.now);

    const cells = [];
    for (let i = 0; i < offset; i++) cells.push('<span class="cal__day cal__day--empty"></span>');

    const monthIds = new Set();
    for (let d = 1; d <= daysInMonth; d++) {
      const date = new Date(year, month, d);
      const key = dayKey(date);
      const list = byDay.get(key) || [];
      for (const item of list) monthIds.add(item.id);
      const dots = list.slice(0, 3).map((e) => `<i style="--c:${esc((S.eventVenue(e) || {}).accent || '#3f4bc8')}"></i>`).join('');
      const more = list.length > 3 ? `<b>+${list.length - 3}</b>` : '';
      cells.push(`<button class="cal__day${key === todayKey ? ' is-today' : ''}${list.length ? ' has-events' : ''}"
        type="button" data-day="${key}" ${list.length ? '' : 'disabled'}>
        <span>${d}</span><em class="cal__dots">${dots}${more}</em>
      </button>`);
    }
    while (cells.length % 7 !== 0) cells.push('<span class="cal__day cal__day--empty"></span>');

    el.calendar.innerHTML = `
      ${calendarSwitch()}
      <header class="cal__head">
        <button class="cal__nav" type="button" data-cal="-1" aria-label="Предыдущий месяц">‹</button>
        <div class="cal__title">
          <b>${monthName(calCursor)}</b>
          <span>${monthIds.size ? monthIds.size + ' ' + S.plural(monthIds.size, 'событие', 'события', 'событий') : 'событий нет'}</span>
        </div>
        <button class="cal__nav" type="button" data-cal="1" aria-label="Следующий месяц">›</button>
      </header>
      <div class="cal__dow">${['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'].map((d) => `<span>${d}</span>`).join('')}</div>
      <div class="cal__grid">${cells.join('')}</div>
      <div class="cal__legend">Точки — события дня. Нажмите на день, чтобы посмотреть афишу.</div>`;
  }

  function openDaySheet(key) {
    const events = (eventsByDay().get(key) || []);
    if (!events.length) return;
    const [y, m, d] = key.split('-').map(Number);
    const date = new Date(y, m - 1, d);
    const label = `${S.WEEKDAYS[(date.getDay() + 6) % 7]}, ${d} ${S.MONTHS[m - 1]}`;
    const body = events.map((e) => cardHTML(e)).join('');
    openSheet(`
      <div class="venue-head venue-head--compact">
        <div class="venue-top">
          <span class="venue-kind">Календарь</span>
          <span class="venue-count">${events.length} ${S.plural(events.length, 'событие', 'события', 'событий')}</span>
        </div>
        <h1 class="venue-title" id="sheet-title">${esc(label)}</h1>
      </div>
      <div class="sheet__body sheet__body--venue">${body}</div>`,
      '', document.activeElement);
  }

  /* ── Экран кабинета ──────────────────────────────────── */

  let profileMode = 'upcoming';
  try { profileMode = localStorage.getItem('afisha-profile-mode') || 'upcoming'; } catch (_) { /* noop */ }

  const isUpcomingEvent = (event) => new Date(event.date_end || event.date_start).getTime() >= Date.now() - 3 * 3600 * 1000;

  function profileThumb(event, extraClass = '') {
    const venue = S.eventVenue(event);
    const accent = (venue && venue.accent) || '#3f4bc8';
    const img = event.image_url
      ? `<img src="${esc(event.image_url)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()">`
      : '';
    return `<span class="pitem__thumb ${extraClass}" style="background:linear-gradient(150deg, ${esc(accent)}, #10131f)">
      ${img}<span class="pitem__thumb-fallback">${esc(event.title.trim().slice(0, 2))}</span>
    </span>`;
  }

  function profileRow(event, kind) {
    const venue = S.eventVenue(event);
    return `<div class="pitem">
      ${profileThumb(event)}
      <button class="pitem__main" type="button" data-event="${esc(event.id)}">
        <b>${esc(event.title)}</b>
        <span>${esc(S.fmtDayShort(event.date_start))} · ${esc(S.eventTime(event))} · ${esc(venue ? venue.short_name || venue.name : '')}${event.is_free ? ' · бесплатно' : event.price_min != null ? ' · от ' + event.price_min + ' ₽' : ''}<i class="pitem__who" data-going-count="${esc(event.id)}"></i></span>
      </button>
      ${kind ? `<button class="pitem__x" type="button" data-profile-remove="${kind}" data-id="${esc(event.id)}" aria-label="Убрать">×</button>` : ''}
    </div>`;
  }

  function profileSection(title, items, kind, emptyHtml) {
    if (!items.length) {
      return `<section class="psection"><h2>${title}</h2><div class="pempty">${emptyHtml}</div></section>`;
    }
    const rows = items.map((e) => profileRow(e, kind)).join('');
    return `<section class="psection"><h2>${title}<span>${items.length}</span></h2><div class="plist">${rows}</div></section>`;
  }

  function nearestHTML(event) {
    if (!event) return '';
    const venue = S.eventVenue(event);
    const price = event.is_free ? 'Бесплатно' : (event.price_min != null ? `от ${event.price_min} ₽` : '');
    const route = venue && venue.lat != null && venue.lng != null
      ? `<a class="btn btn--ghost" href="https://yandex.ru/maps/?rtext=~${venue.lat},${venue.lng}&rtt=auto" target="_blank" rel="noopener noreferrer">Маршрут</a>`
      : '';
    return `<section class="pnext">
      <div class="pnext__row">
        ${profileThumb(event, 'pitem__thumb--lg')}
        <div class="pnext__info">
          <span class="pnext__label">Ближайшее событие</span>
          <b>${esc(event.title)}</b>
          <span>${esc(S.fmtDayShort(event.date_start))} · ${esc(S.eventTime(event))}${venue ? ' · ' + esc(venue.short_name || venue.name) : ''}${price ? ' · ' + esc(price) : ''}</span>
        </div>
      </div>
      <div class="pnext__actions">
        <button class="btn btn--primary" type="button" data-event="${esc(event.id)}">Открыть</button>
        ${route}
      </div>
    </section>`;
  }

  function historySection(items) {
    if (!items.length) {
      return `<section class="psection"><h2>Недавно смотрел</h2><p class="pempty">История появится, когда откроете события.</p></section>`;
    }
    const rows = items.slice(0, 6).map((e) => profileRow(e, 'history')).join('');
    return `<section class="psection"><h2>Недавно смотрел<span>${items.length}</span></h2>
      <div class="plist">${rows}</div>
      <div class="profile-actions"><button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="clear-history">Очистить историю</button></div>
    </section>`;
  }

  function recommendationScore(event, weights) {
    const list = [...(event.genres || []), ...(event.tags || [])];
    return list.reduce((sum, tag) => sum + (weights.get(tag) || 0), 0);
  }

  function recommendEvents(limit = 3) {
    const weights = new Map();
    const add = (event, weight) => {
      if (!event) return;
      [...(event.genres || []), ...(event.tags || [])].forEach((tag) => {
        weights.set(tag, (weights.get(tag) || 0) + weight);
      });
    };
    [...FAVS].map((id) => S.findEvent(id)).forEach((e) => add(e, 2));
    [...GOING].map((id) => S.findEvent(id)).forEach((e) => add(e, 3));
    HISTORY.slice(0, 10).map((id) => S.findEvent(id)).forEach((e) => add(e, 1));
    if (!weights.size) return [];

    const seen = new Set([...FAVS, ...GOING]);
    const nowMs = Date.now();
    return S.events
      .filter((e) => !seen.has(e.id) && new Date(e.date_end || e.date_start).getTime() >= nowMs)
      .map((e) => ({ e, score: recommendationScore(e, weights), date: e.date_start }))
      .filter((row) => row.score > 0)
      .sort((a, b) => (b.score - a.score) || String(a.date).localeCompare(String(b.date)))
      .slice(0, limit)
      .map((row) => row.e);
  }

  function insightsHTML(favsAll, goingAll, history) {
    if (!favsAll.length && !goingAll.length && !history.length) return '';

    const weights = new Map();
    const put = (event, weight) => {
      if (!event) return;
      [...(event.genres || []), ...(event.tags || [])].forEach((tag) => weights.set(tag, (weights.get(tag) || 0) + weight));
    };
    [...favsAll, ...goingAll].forEach((e) => put(e, 2));
    history.forEach((e) => put(e, 1));
    const topGenre = [...weights.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || '';

    const venueCount = new Map();
    [...favsAll, ...goingAll, ...history].forEach((e) => {
      const v = S.eventVenue(e);
      if (v) venueCount.set(v.name, (venueCount.get(v.name) || 0) + 1);
    });
    const topVenue = [...venueCount.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || '';

    const now = Date.now();
    const visited = goingAll.filter((e) => new Date(e.date_end || e.date_start).getTime() < now).length;
    const upcoming = goingAll.filter((e) => new Date(e.date_end || e.date_start).getTime() >= now).length;

    return `<section class="psection">
      <h2>Ваши итоги</h2>
      <div class="pstats">
        <div><b>${visited}</b><span>отмечено «иду» и уже прошло</span></div>
        <div><b>${upcoming}</b><span>впереди</span></div>
        <div><b>${esc(topGenre || '—')}</b><span>любимый жанр</span></div>
      </div>
      ${topVenue ? `<p class="pempty">Чаще всего выбираете: <b>${esc(topVenue)}</b></p>` : ''}
    </section>`;
  }

  function shareList() {
    const now = Date.now();
    const upcoming = [...new Set([...GOING, ...FAVS])]
      .map((id) => S.findEvent(id))
      .filter((e) => e && new Date(e.date_end || e.date_start).getTime() >= now)
      .sort((a, b) => String(a.date_start).localeCompare(String(b.date_start)))
      .slice(0, 8);
    if (!upcoming.length) {
      toast('Список пуст — добавьте события в избранное или «я иду»');
      return;
    }
    const text = 'Мои планы — Афиша Кургана:\n' +
      upcoming.map((e) => `• ${S.fmtDayShort(e.date_start)} — ${e.title}`).join('\n') +
      '\nhttps://afisha-kurgan.ru/';
    if (navigator.share) {
      navigator.share({ title: 'Мои планы', text }).catch(() => {});
    } else if (navigator.clipboard) {
      navigator.clipboard.writeText(text).then(() => toast('Список скопирован')).catch(() => toast('Не удалось скопировать'));
    } else {
      toast('Список готов — поделитесь ссылкой на афишу');
    }
  }

  function recommendationsHTML() {
    const items = recommendEvents(3);
    if (!items.length) return '';
    const rows = items.map((event) => profileRow(event, '')).join('');
    return `<section class="psection"><h2>Вам может понравиться</h2><div class="plist">${rows}</div></section>`;
  }

  let profileTab = 'home';
  try { profileTab = localStorage.getItem('afisha-profile-tab') || 'home'; } catch (_) { /* noop */ }

  function profileTabBar() {
    const tabs = [['home', 'Главное'], ['events', 'Мои события'], ['recs', 'Рекомендации'], ['settings', 'Настройки']];
    return `<div class="profile-tabs" role="tablist">${tabs.map(([id, label]) =>
      `<button class="profile-tab${profileTab === id ? ' is-active' : ''}" type="button" role="tab"
        data-profile-tab="${id}" aria-selected="${profileTab === id}">${label}</button>`).join('')}</div>`;
  }

  function profileHome(favsUpcoming, goingUpcoming, visited, topGenre, soon, todayCount) {
    const merged = [];
    const seen = new Set();
    for (const e of [...goingUpcoming, ...favsUpcoming]) {
      if (seen.has(e.id)) continue;
      seen.add(e.id);
      merged.push(e);
      if (merged.length >= 4) break;
    }
    const rows = merged.map((e) => profileRow(e, GOING.has(e.id) ? 'going' : 'fav')).join('');
    return `
      ${nearestHTML(soon)}
      ${todayCount > 0 ? `<button class="home-today" type="button" data-profile-action="show-today">
        <b>Сегодня в афише: ${todayCount}</b><span>Смотреть события дня →</span></button>` : ''}
      ${visited > 0 ? `<p class="home-line">Вы были на ${visited} ${visited === 1 ? 'событии' : 'событиях'}${topGenre ? ` · любимый жанр — ${esc(topGenre)}` : ''}</p>` : ''}
      <section class="psection">
        <h2>Ближайшие</h2>
        ${merged.length ? `<div class="plist">${rows}</div>
          <div class="profile-actions"><button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-tab="events">Все мои события</button></div>`
          : `<p class="pempty">Пока пусто. Найдите событие по душе — оно появится здесь.</p>
             <div class="profile-actions"><button class="btn btn--primary" type="button" data-profile-action="show-list">Смотреть афишу</button></div>`}
      </section>
      <section class="psection">
        <h2>Друзья</h2>
        <p class="pempty" data-friends-summary>${FRIENDS.size ? `Друзей: ${FRIENDS.size}` : 'Пока нет друзей. Добавьте по коду или пригласите ссылкой.'}</p>
        <div class="profile-actions">
          <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="friends">Друзья и «кто идёт»</button>
        </div>
      </section>
      <div class="profile-quick">
        <button class="btn btn--ghost" type="button" data-profile-action="share">Поделиться афишей</button>
        <button class="btn btn--ghost" type="button" data-profile-action="share-list">Мои планы</button>
        <button class="btn btn--ghost" type="button" data-profile-action="suggest">Предложить событие</button>
      </div>`;
  }

  function profileEvents(favsUpcoming, goingUpcoming, favsPast, goingPast, history) {
    const past = profileMode === 'past';
    const favs = past ? favsPast : favsUpcoming;
    const going = past ? goingPast : goingUpcoming;
    return `
      <div class="ptabs" role="tablist">
        <button class="ptab${past ? '' : ' is-active'}" type="button" data-profile-mode="upcoming">Предстоящие<span>${favsUpcoming.length + goingUpcoming.length}</span></button>
        <button class="ptab${past ? ' is-active' : ''}" type="button" data-profile-mode="past">Прошедшие<span>${favsPast.length + goingPast.length}</span></button>
      </div>

      ${profileSection('Избранное', favs, 'fav', past
        ? '<p>Здесь появятся события из избранного после их окончания.</p>'
        : `<p>Пока пусто. Найдите событие по душе — избранное соберётся здесь.</p>
           <div class="profile-actions"><button class="btn btn--primary" type="button" data-profile-action="show-list">Смотреть афишу</button></div>`)}

      ${profileSection('Я иду', going, 'going', past
        ? '<p>Здесь появятся события, на которые вы собирались, после их окончания.</p>'
        : `<p>Отметьте «Я иду» в карточке события — напомним заранее и покажем, кто ещё идёт.</p>
           <div class="profile-actions"><button class="btn btn--primary" type="button" data-profile-action="show-list">Найти события</button></div>`)}

      ${past ? historySection(history) : ''}`;
  }

  function profileRecs() {
    const items = recommendEvents(6);
    if (!items.length) {
      return `<section class="psection"><h2>Вам может понравиться</h2>
        <p class="pempty">Пока нечего советовать — добавьте пару событий в избранное или отметьте «Я иду».</p>
        <div class="profile-actions"><button class="btn btn--primary" type="button" data-profile-action="show-list">Смотреть афишу</button></div>
      </section>`;
    }
    return `<section class="psection"><h2>Вам может понравиться</h2>
      <div class="plist">${items.map((e) => profileRow(e, '')).join('')}</div>
      ${insightsHTML([], [], [])}
    </section>`;
  }

  function profileSettings() {
    return `
      <section class="psection">
        <h2>Напоминания</h2>
        ${!pushSupported()
          ? '<p class="pempty">Этот браузер не поддерживает уведомления. Добавьте приложение на главный экран (iPhone) или откройте в Chrome (Android).</p>'
          : pushEndpoint()
            ? `<p class="pempty">Напомним о событиях из «Я иду». Выберите, когда:</p>
               <label class="check check--row"><input type="checkbox" data-remind="day"${remindPrefs().day ? ' checked' : ''}> За день</label>
               <label class="check check--row"><input type="checkbox" data-remind="soon"${remindPrefs().soon ? ' checked' : ''}> За 2 часа</label>
               <div class="profile-actions">
                 <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="push-test">Проверить уведомление</button>
                 <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="push-off">Выключить напоминания</button>
               </div>`
            : `<p class="pempty">Напомним за день до события из «Я иду». Работает, даже если приложение закрыто.</p>
               <div class="profile-actions">
                 <button class="btn btn--primary" type="button" data-profile-action="push-on">Включить напоминания</button>
               </div>`}
      </section>

      <section class="psection">
        <h2>Синхронизация</h2>
        ${syncCode()
          ? `<div class="sync-code"><span>Код переноса</span><b>${esc(syncCode())}</b></div>
             <p class="pempty">Введите этот код на другом устройстве — избранное и «я иду» станут общими.</p>
             <p class="pempty">${syncStatusLabel()}</p>
             <div class="profile-actions">
               <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="sync-push">Синхронизировать сейчас</button>
               <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="sync-enter">Ввести другой код</button>
             </div>`
          : `<p class="pempty">Получите код — и открывайте кабинет с тем же содержимым на телефоне и компьютере.</p>
             <div class="profile-actions">
               <button class="btn btn--primary" type="button" data-profile-action="sync-create">Получить код</button>
               <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="sync-enter">У меня есть код</button>
             </div>`}
      </section>

      <section class="psection">
        <h2>Данные</h2>
        <div class="profile-actions">
          <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="ics">Календарь избранного (.ics)</button>
          <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="ics-going">Календарь «Я иду» (.ics)</button>
          <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="export">Сохранить копию</button>
          <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="import">Загрузить копию</button>
          <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="clear">Очистить всё</button>
        </div>
        <input type="file" id="profile-import" accept="application/json" hidden>
        <p class="pempty">Копия — обычный JSON: переносит избранное, «иду» и историю.</p>
      </section>

      <section class="psection">
        <h2>Другое</h2>
        <div class="profile-actions">
          <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="invite">Пригласить друга</button>
          <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="suggest">Предложить событие</button>
        </div>
      </section>

      <details class="pabout">
        <summary>О приложении</summary>
        <p class="pempty">Версия: <b>${esc(APP_BUILD || '—')}</b>. Данные хранятся только в этом браузере.</p>
        <p class="pempty"><a class="link" href="https://stats.uptimerobot.com/aYpkqf3V30" target="_blank" rel="noopener">Статус сервиса</a></p>
        <p class="pempty"><a class="link" href="/org/" target="_blank" rel="noopener">Кабинет площадки</a> — для организаций.</p>
        <div class="profile-actions">
          <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="check-update">Проверить обновление</button>
          <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="force-update">Обновить принудительно</button>
        </div>
      </details>`;
  }

  function suggestAuthor() {
    try {
      const row = document.cookie.split('; ').find((r) => r.startsWith('afisha_author='));
      if (!row) return { name: '', contact: '' };
      const data = JSON.parse(decodeURIComponent(row.slice('afisha_author='.length)));
      return { name: data.name || '', contact: data.contact || '' };
    } catch (_) {
      return { name: '', contact: '' };
    }
  }

  function saveSuggestAuthor(name, contact) {
    const value = encodeURIComponent(JSON.stringify({ name, contact }));
    document.cookie = `afisha_author=${value}; max-age=15552000; path=/; SameSite=Lax`;
  }

  function openSuggestSheet() {
    const author = suggestAuthor();
    const venues = [...S.venues].sort((a, b) => (a.short_name || a.name).localeCompare(b.short_name || b.name, 'ru'));
    const options = venues.map((v) => `<option value="${esc(v.id)}">${esc(v.short_name || v.name)}</option>`).join('');
    openSheet(`
      <div class="venue-head venue-head--compact">
        <div class="venue-top"><span class="venue-kind">Предложка</span></div>
        <h1 class="venue-title" id="sheet-title">Предложить событие</h1>
        <div class="venue-addr">Знаете событие, которого нет в афише? Напишите — редактор проверит и добавит.</div>
      </div>
      <div class="sheet__body suggest-form">
        <form id="suggest-form" autocomplete="off">
          <label>Название<input name="title" required maxlength="200" placeholder="Например, концерт в парке"></label>
          <div class="suggest-row">
            <label>Дата<input name="date" type="date" required></label>
            <label>Время<input name="time" type="time" required></label>
          </div>
          <label>Площадка<select name="venue_id" required><option value="">Выберите площадку</option>${options}</select></label>
          <label>Описание<textarea name="description" rows="4" maxlength="2000" placeholder="Что будет, кто выступает, почему идти"></textarea></label>
          <label>Ссылка на событие или билеты<input name="ticket_url" type="url" placeholder="https://…"></label>
          <div class="suggest-row">
            <label>Ваше имя<input name="author_name" maxlength="80" placeholder="Как к вам обращаться"></label>
            <label>Контакт<input name="author_contact" maxlength="120" placeholder="телефон, VK или e-mail"></label>
          </div>
          <button class="btn btn--primary btn--ghost-wide" type="submit">Отправить на проверку</button>
        </form>
      </div>`, '', document.activeElement);
    const form = document.getElementById('suggest-form');
    if (form) {
      form.date.value = dayKey(state.now);
      form.time.value = '19:00';
      form.author_name.value = author.name;
      form.author_contact.value = author.contact;
    }
  }

  function renderProfile() {
    if (!el.profile) return;
    loadGoingCounts();
    const toEvent = (id) => S.findEvent(id);
    const byDate = (a, b) => String(a.date_start).localeCompare(String(b.date_start));

    const favsAll = [...FAVS].map(toEvent).filter(Boolean).sort(byDate);
    const goingAll = [...GOING].map(toEvent).filter(Boolean).sort(byDate);
    const history = HISTORY.map(toEvent).filter(Boolean);

    const favsUpcoming = favsAll.filter(isUpcomingEvent);
    const goingUpcoming = goingAll.filter(isUpcomingEvent);
    const favsPast = favsAll.filter((e) => !isUpcomingEvent(e)).reverse();
    const goingPast = goingAll.filter((e) => !isUpcomingEvent(e)).reverse();

    const soon = goingUpcoming[0] || favsUpcoming[0];
    const soonCount = new Set([...favsUpcoming.map((e) => e.id), ...goingUpcoming.map((e) => e.id)]).size;
    const name = profileName();

    // любимый жанр для строки на главной
    const weights = new Map();
    [...favsAll, ...goingAll, ...history].forEach((e) => {
      [...(e.genres || []), ...(e.tags || [])].forEach((tag) => weights.set(tag, (weights.get(tag) || 0) + 1));
    });
    const topGenre = [...weights.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || '';
    const visited = goingPast.length;
    const todayKey = S.dateKey(new Date().toISOString());
    const todayCount = S.events.filter((e) => S.displayDay(e) === todayKey).length;

    const content = profileTab === 'events'
      ? profileEvents(favsUpcoming, goingUpcoming, favsPast, goingPast, history)
      : profileTab === 'recs'
        ? profileRecs()
        : profileTab === 'settings'
          ? profileSettings()
          : profileHome(favsUpcoming, goingUpcoming, visited, topGenre, soon, todayCount);

    el.profile.innerHTML = `
      <header class="profile-head">
        <div class="profile-avatar">${esc((name || 'Г').slice(0, 1).toUpperCase())}</div>
        <div class="profile-id">
          <b>${esc(name || 'Гость')}</b>
          <span>${soonCount > 0 ? `Предстоящих: ${soonCount}` : 'Данные хранятся только в этом браузере'}</span>
        </div>
        <button class="btn btn--ghost btn--ghost-wide" type="button" data-profile-action="name">Изменить</button>
      </header>

      ${profileTabBar()}
      ${content}`;
  }

  /* ── Push-напоминания ────────────────────────────────── */
  const PUSH_KEY = 'afisha-push-endpoint';
  const REMIND_KEY = 'afisha-remind-prefs';

  function remindPrefs() {
    try {
      return { day: true, soon: false, ...(JSON.parse(localStorage.getItem(REMIND_KEY) || '{}')) };
    } catch (_) {
      return { day: true, soon: false };
    }
  }

  function saveRemindPrefs(prefs) {
    try { localStorage.setItem(REMIND_KEY, JSON.stringify(prefs)); } catch (_) { /* noop */ }
  }

  async function pushPrefsUpdate() {
    const endpoint = pushEndpoint();
    if (!endpoint) return;
    try {
      await fetch('/api/push/events', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ endpoint, prefs: remindPrefs(), events: [...GOING], favorites: [...FAVS] }),
      });
    } catch (_) { /* тихо */ }
  }

  const pushSupported = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  const pushEndpoint = () => { try { return localStorage.getItem(PUSH_KEY) || ''; } catch (_) { return ''; } };

  function b64ToBytes(base64) {
    const pad = '='.repeat((4 - (base64.length % 4)) % 4);
    const raw = atob((base64 + pad).replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  }

  async function enablePush() {
    if (!pushSupported()) { toast('Браузер не поддерживает уведомления'); return; }
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') { toast('Уведомления запрещены в настройках браузера'); renderProfile(); return; }
    try {
      const reg = await navigator.serviceWorker.ready;
      const { key } = await (await fetch('/api/push/key')).json();
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(key) });
      await fetch('/api/push/subscribe', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ subscription: sub.toJSON(), events: [...GOING], favorites: [...FAVS], prefs: remindPrefs() }),
      });
      try { localStorage.setItem(PUSH_KEY, sub.endpoint); } catch (_) { /* noop */ }
      renderProfile();
      toast('Напоминания включены');
    } catch (err) {
      toast('Не удалось включить: ' + (err.message || 'ошибка'));
    }
  }

  async function disablePush() {
    try {
      const reg = await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.getSubscription();
      if (sub) {
        await fetch('/api/push/events', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ endpoint: sub.endpoint, events: [] }),
        });
        await sub.unsubscribe();
      }
    } catch (_) { /* noop */ }
    try { localStorage.removeItem(PUSH_KEY); } catch (_) { /* noop */ }
    renderProfile();
    toast('Напоминания выключены');
  }

  function syncPushEvents() {
    const endpoint = pushEndpoint();
    if (!endpoint) return;
    fetch('/api/push/events', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ endpoint, events: [...GOING], favorites: [...FAVS] }),
    }).catch(() => { /* офлайн */ });
  }

  /* ── Синхронизация по коду между устройствами ────────── */
  const SYNC_KEY = 'afisha-sync-code';
  const SYNC_AT_KEY = 'afisha-sync-at';

  function markSynced() {
    try { localStorage.setItem(SYNC_AT_KEY, String(Date.now())); } catch (_) { /* noop */ }
  }

  function syncStatusLabel() {
    let at = 0;
    try { at = Number(localStorage.getItem(SYNC_AT_KEY) || 0); } catch (_) { at = 0; }
    if (!at) return 'Автосинхронизация: включится при первом изменении.';
    const minutes = Math.max(0, Math.round((Date.now() - at) / 60000));
    if (minutes < 1) return 'Обновлено только что';
    if (minutes < 60) return `Обновлено ${minutes} мин назад`;
    const hours = Math.round(minutes / 60);
    return `Обновлено ${hours} ч назад`;
  }
  const syncCode = () => { try { return localStorage.getItem(SYNC_KEY) || ''; } catch (_) { return ''; } };

  function profilePayload() {
    return { name: profileName(), favorites: [...FAVS], going: [...GOING], history: HISTORY };
  }

  function mergeProfile(data) {
    if (!data) return;
    FAVS = new Set([...FAVS, ...(data.favorites || [])]);
    GOING = new Set([...GOING, ...(data.going || [])]);
    HISTORY = [...new Set([...(data.history || []), ...HISTORY])].slice(0, 30);
    if (data.name && !profileName()) setProfileName(String(data.name));
    saveFavs();
    writeSet(GOING_KEY, GOING);
    try { localStorage.setItem(HISTORY_KEY, JSON.stringify(HISTORY)); } catch (_) { /* noop */ }
  }

  async function syncSave(code) {
    const res = await fetch('/api/sync/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code: code || undefined, profile: profilePayload() }),
    });
    if (!res.ok) throw new Error('сервер не сохранил');
    markSynced();
    return res.json();
  }

  async function syncLoad(code) {
    const res = await fetch('/api/sync/load?code=' + encodeURIComponent(code));
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || 'код не найден');
    markSynced();
    return data.profile;
  }

  let syncTimer = null;
  function scheduleSync() {
    const code = syncCode();
    if (!code) return;
    clearTimeout(syncTimer);
    syncTimer = setTimeout(() => { syncSave(code).catch(() => { /* тихо */ }); }, 2500);
  }

  /* ── Друзья: по коду синхронизации ───────────────────── */

  function ensureSyncCode() {
    const code = syncCode();
    if (code) return Promise.resolve(code);
    return syncSave().then((res) => {
      try { localStorage.setItem(SYNC_KEY, res.code); } catch (_) { /* noop */ }
      return res.code;
    });
  }

  async function loadFriends() {
    const codes = [...FRIENDS];
    const next = new Map();
    await Promise.all(codes.map(async (code) => {
      try {
        const res = await fetch('/api/sync/load?code=' + encodeURIComponent(code));
        if (!res.ok) return;
        const data = await res.json();
        if (data.profile) next.set(code, data.profile);
      } catch (_) { /* тихо */ }
    }));
    friendsCache = next;
    updateFriendsUI();
  }

  const friendName = (code) => {
    const profile = friendsCache.get(code);
    return (profile && profile.name) || 'Без имени';
  };

  function friendsGoingNames(id) {
    return [...FRIENDS]
      .map((code) => friendsCache.get(code))
      .filter((profile) => profile && Array.isArray(profile.going) && profile.going.includes(id))
      .map((profile) => profile.name || 'Без имени');
  }

  function friendsListHTML() {
    if (!FRIENDS.size) return '<p class="pempty">Друзей пока нет.</p>';
    return [...FRIENDS].map((code) => `<div class="friend-row">
      <span>${esc(friendName(code))}</span><code>${esc(code)}</code>
      <button type="button" data-friend-del="${esc(code)}" aria-label="Удалить друга">×</button>
    </div>`).join('');
  }

  function updateFriendsUI() {
    document.querySelectorAll('[data-friends-going]').forEach((node) => {
      const names = friendsGoingNames(node.dataset.friendsGoing);
      node.hidden = !names.length;
      node.innerHTML = names.length ? `Друзья идут: <b>${names.map(esc).join(', ')}</b>` : '';
    });
    document.querySelectorAll('[data-friends-summary]').forEach((node) => {
      node.textContent = FRIENDS.size
        ? `Друзей: ${FRIENDS.size} · ${[...FRIENDS].map(friendName).join(', ')}`
        : 'Пока нет друзей. Добавьте по коду или пригласите ссылкой.';
    });
    document.querySelectorAll('[data-friends-list]').forEach((node) => {
      node.innerHTML = friendsListHTML();
    });
  }

  function friendsSheetHTML(code) {
    const link = code ? `${location.origin}/?friend=${encodeURIComponent(code)}` : '';
    return `<div class="venue-head venue-head--compact">
        <div class="venue-top"><span class="venue-kind">Друзья</span></div>
        <h1 class="venue-title" id="sheet-title">Друзья и «кто идёт»</h1>
        <div class="venue-addr">Добавьте друзей по коду — увидите, на какие события они идут.</div>
      </div>
      <div class="sheet__body">
        ${code ? `<div class="friends-code">
          <span>Мой код</span><b>${esc(code)}</b>
          <button class="btn btn--ghost btn--mini" type="button" data-friend-copy="${esc(link)}">Скопировать ссылку</button>
        </div>` : `<p class="pempty">Код ещё не создан — он появится автоматически, когда вы отметите «Я иду».</p>
          <div class="profile-actions"><button class="btn btn--ghost btn--mini" type="button" data-friend-make>Создать код</button></div>`}
        <form id="friend-form" class="friend-form" autocomplete="off">
          <input name="code" placeholder="Код друга, 8 символов" maxlength="12" required>
          <button class="btn btn--primary" type="submit">Добавить</button>
        </form>
        <div class="friends-list" data-friends-list>${friendsListHTML()}</div>
      </div>`;
  }

  function openFriendsSheet() {
    openSheet(friendsSheetHTML(syncCode()), '', document.activeElement);
    loadFriends();
  }

  async function addFriend(codeValue) {
    const code = String(codeValue || '').trim().toLowerCase();
    if (!/^[a-z0-9]{8}$/.test(code)) { toast('Код друга — 8 букв или цифр'); return false; }
    if (code === syncCode()) { toast('Это ваш код'); return false; }
    try {
      const res = await fetch('/api/sync/load?code=' + encodeURIComponent(code));
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'код не найден');
      FRIENDS.add(code);
      writeSet(FRIENDS_KEY, FRIENDS);
      friendsCache.set(code, data.profile || {});
      await loadFriends();
      if (document.getElementById('friend-form')) openSheet(friendsSheetHTML(syncCode()), '', document.activeElement);
      toast('Друг добавлен: ' + friendName(code));
      return true;
    } catch (err) {
      toast('Не получилось: ' + err.message, 4000);
      return false;
    }
  }

  /* ── Диалоги приложения (вместо системных prompt/confirm) ── */

  function appDialog({ title, text = '', value = null, placeholder = '', ok = 'Сохранить', cancel = 'Отмена', danger = false }) {
    return new Promise((resolve) => {
      const overlay = document.createElement('div');
      overlay.className = 'adialog';
      overlay.innerHTML = `
        <div class="adialog__box" role="dialog" aria-modal="true" aria-label="${esc(title)}">
          <h3>${esc(title)}</h3>
          ${text ? `<p>${esc(text)}</p>` : ''}
          ${value !== null ? `<input class="adialog__input" value="${esc(value)}" placeholder="${esc(placeholder)}" maxlength="80">` : ''}
          <div class="adialog__actions">
            <button class="btn btn--ghost" type="button" data-a="no">${esc(cancel)}</button>
            <button class="btn ${danger ? 'btn--danger' : 'btn--primary'}" type="button" data-a="yes">${esc(ok)}</button>
          </div>
        </div>`;
      const input = overlay.querySelector('.adialog__input');
      const finish = (v) => {
        overlay.remove();
        document.removeEventListener('keydown', onKey);
        resolve(v);
      };
      const onKey = (ev) => {
        if (ev.key === 'Escape') finish(null);
        if (ev.key === 'Enter' && value !== null) finish(input.value);
      };
      overlay.addEventListener('click', (ev) => {
        if (ev.target === overlay) { finish(null); return; }
        const btn = ev.target.closest('[data-a]');
        if (!btn) return;
        finish(btn.dataset.a === 'yes' ? (value !== null ? input.value : true) : null);
      });
      document.addEventListener('keydown', onKey);
      document.body.appendChild(overlay);
      if (input) { input.focus(); input.select(); }
    });
  }

  const appPrompt = (title, value = '', placeholder = '') => appDialog({ title, value, placeholder });
  const appConfirm = (title, text = '', opts = {}) => appDialog({ title, text, ok: opts.ok || 'Очистить', danger: true });

  /* ── «Друзья идут»: обезличенный счётчик отметок ──────── */
  let goingCounts = {};

  async function loadGoingCounts() {
    try {
      const res = await fetch('/api/going');
      if (!res.ok) return;
      goingCounts = (await res.json()).counts || {};
      refreshGoingLabels();
      if (state.sort === 'popularity') renderList();
    } catch (_) { /* нет сети — просто не показываем */ }
  }

  function goingLabel(id) {
    const n = goingCounts[id] || 0;
    return n > 0 ? `${n} ${n === 1 ? 'идёт' : 'идут'}` : '';
  }

  function refreshGoingLabels() {
    for (const btn of document.querySelectorAll('[data-going]')) {
      const value = btn.querySelector('b');
      if (!value) continue;
      const id = btn.dataset.going;
      const mine = GOING.has(id) ? '✓ в кабинете' : 'Отметить →';
      const who = goingLabel(id);
      value.textContent = who ? `${mine} · ${who}` : mine;
    }
    for (const node of document.querySelectorAll('[data-going-count]')) {
      const who = goingLabel(node.dataset.goingCount);
      node.textContent = who ? ` · ${who}` : '';
    }
  }

  async function sendGoing(id, delta) {
    try {
      const res = await fetch('/api/going', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id, delta }),
      });
      if (res.ok) {
        const data = await res.json();
        goingCounts[id] = data.count;
        refreshGoingLabels();
      }
    } catch (_) { /* офлайн — счётчик догонит позже */ }
  }

  function allFavoritesICS(ids = [...FAVS]) {
    const events = ids.map((id) => S.findEvent(id)).filter(Boolean);
    if (!events.length) return null;
    const fmt = (d) => d.toISOString().replace(/[-:]/g, '').split('.')[0] + 'Z';
    const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Afisha Kurgan//RU'];
    for (const e of events) {
      const start = new Date(e.date_start);
      const end = new Date(start.getTime() + 2 * 3600 * 1000);
      const venue = S.eventVenue(e);
      lines.push(
        'BEGIN:VEVENT',
        `UID:${e.id}@afisha-kurgan`,
        `DTSTAMP:${fmt(new Date())}`,
        `DTSTART:${fmt(start)}`,
        `DTEND:${fmt(end)}`,
        `SUMMARY:${e.title.replace(/[,;\\]/g, ' ')}`,
        `LOCATION:${(venue ? venue.address : '').replace(/[,;\\]/g, ' ')}`,
        `URL:${(e.ticket_url || e.source_url || '').replace(/[,;]/g, '')}`,
        'BEGIN:VALARM',
        'TRIGGER:-P1D',
        'ACTION:DISPLAY',
        'DESCRIPTION:Напоминание об афише',
        'END:VALARM',
        'END:VEVENT',
      );
    }
    lines.push('END:VCALENDAR');
    return lines.join('\r\n');
  }

  function downloadBlob(content, filename, type) {
    const blob = new Blob([content], { type });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  }

  function exportProfile() {
    const payload = {
      app: 'afisha-kurgan',
      version: 1,
      exported_at: new Date().toISOString(),
      name: profileName(),
      favorites: [...FAVS],
      going: [...GOING],
      history: HISTORY,
    };
    downloadBlob(JSON.stringify(payload, null, 2), 'afisha-profile.json', 'application/json');
    toast('Копия сохранена');
  }

  async function importProfile(file) {
    try {
      const data = JSON.parse(await file.text());
      FAVS = new Set([...FAVS, ...(data.favorites || [])]);
      GOING = new Set([...GOING, ...(data.going || [])]);
      HISTORY = [...new Set([...(data.history || []), ...HISTORY])].slice(0, 30);
      if (data.name) setProfileName(String(data.name));
      saveFavs();
      writeSet(GOING_KEY, GOING);
      try { localStorage.setItem(HISTORY_KEY, JSON.stringify(HISTORY)); } catch (_) { /* noop */ }
      renderCollections();
      renderProfile();
      toast('Копия загружена');
    } catch (_) {
      toast('Не удалось прочитать файл');
    }
  }

  /* ── Маршрут на вечер ────────────────────────────────── */

  const ROUTE_BUDGETS = [
    { id: 'free', label: 'Бесплатно', test: (e) => !!e.is_free },
    { id: '500', label: 'до 500 ₽', test: (e) => e.is_free || (e.price_min != null && e.price_min <= 500) },
    { id: '1500', label: 'до 1 500 ₽', test: (e) => e.is_free || (e.price_min == null || e.price_min <= 1500) },
    { id: 'any', label: 'Без ограничений', test: () => true },
  ];

  const ROUTE_TIMES = [
    { id: 'evening', label: 'Вечер', from: 17, to: 24 },
    { id: 'day', label: 'Днём', from: 10, to: 17 },
    { id: 'any', label: 'Любое время', from: 0, to: 24 },
  ];

  const ROUTE_GENRES = [
    { id: 'any', label: 'Любой жанр' },
    { id: 'Концерт', label: 'Концерт' },
    { id: 'Спектакль', label: 'Спектакль' },
    { id: 'Детям', label: 'Детям' },
  ];

  const routeChoice = { budget: 'any', time: 'evening', genre: 'any' };

  function hourOf(iso) { return Number((iso || '').slice(11, 13)); }

  function buildEvening() {
    const budget = ROUTE_BUDGETS.find((b) => b.id === routeChoice.budget) || ROUTE_BUDGETS[3];
    const time = ROUTE_TIMES.find((t) => t.id === routeChoice.time) || ROUTE_TIMES[2];

    const pool = S.selectEvents({ filter: 'all', now: state.now })
      .filter((e) => budget.test(e))
      .filter((e) => {
        const h = hourOf(e.date_start);
        return h >= time.from && h < time.to;
      })
      .filter((e) => routeChoice.genre === 'any' || eventHasTag(e, routeChoice.genre))
      .sort((a, b) => a.date_start.localeCompare(b.date_start));

    const byDay = new Map();
    for (const e of pool) {
      const key = e.date_start.slice(0, 10);
      if (!byDay.has(key)) byDay.set(key, []);
      byDay.get(key).push(e);
    }

    const pick = (list, strict) => {
      const picked = [list[0]];
      for (const candidate of list.slice(1)) {
        if (picked.length >= 3) break;
        const last = picked[picked.length - 1];
        const gap = (new Date(candidate.date_start) - new Date(last.date_start)) / 60000;
        if (gap < 90) continue;
        // один и тот же спектакль в другой сеанс — не «второе событие вечера»
        const sameTitle = picked.some((p) => p.title.trim().toLowerCase() === candidate.title.trim().toLowerCase());
        if (sameTitle) continue;
        const sameVenue = picked.some((p) => p.venue_id === candidate.venue_id);
        if (strict && sameVenue) continue;
        picked.push(candidate);
      }
      return picked;
    };

    for (const [day, list] of [...byDay.entries()].sort()) {
      if (list.length < 2) continue;
      // сначала пробуем разные площадки, потом разрешаем одну и ту же
      const strict = pick(list, true);
      if (strict.length >= 2) return { day, items: strict };
      const relaxed = pick(list, false);
      if (relaxed.length >= 2) return { day, items: relaxed };
    }
    return null;
  }

  function openExtra(kind) {
    const head = (title, hint) => `
      <div class="venue-head venue-head--compact">
        <div class="venue-top"><span class="venue-kind">Фильтр</span></div>
        <h1 class="venue-title" id="sheet-title">${esc(title)}</h1>
        <div class="venue-addr">${esc(hint)}</div>
      </div>`;

    const actions = (k) => `<div class="profile-actions">
      <button class="btn btn--primary" type="button" data-xf-apply="${k}">Применить</button>
      <button class="btn btn--ghost btn--ghost-wide" type="button" data-xf-clear="${k}">Сбросить</button>
    </div>`;

    let body = '';

    if (kind === 'date') {
      const today = dayKey(state.now);
      const weekdays = [7, 1, 2, 3, 4, 5, 6]; // вс..сб, как в getDay
      const wd = state.now.getDay();
      const toSat = (6 - wd + 7) % 7;
      const toSun = (0 - wd + 7) % 7;
      const saturday = dayKey(new Date(state.now.getTime() + toSat * 86400e3));
      const sunday = dayKey(new Date(state.now.getTime() + toSun * 86400e3));

      body = `<label class="xf-field">Выберите день
          <input type="date" id="xf-date" value="${esc(state.dateFrom || today)}">
        </label>
        <div class="wizard__options xf-quick">
          <button class="chip" type="button" data-date-pick="${today}">Сегодня</button>
          ${saturday !== today ? `<button class="chip" type="button" data-date-pick="${saturday}">Суббота · ${shortDay(saturday)}</button>` : ''}
          ${sunday !== today ? `<button class="chip" type="button" data-date-pick="${sunday}">Воскресенье · ${shortDay(sunday)}</button>` : ''}
        </div>
        ${actions('date')}`;
      openSheet(head('По дате', 'Покажем афишу выбранного дня') + `<div class="sheet__body">${body}</div>`, '', document.activeElement);
      return;
    }

    if (kind === 'radius') {
      body = `<div class="wizard__options xf-radius-list">
          ${RADII.map((r) => `<button class="chip${state.radiusKm === r ? ' is-on' : ''}" type="button"
            data-radius-choice="${r}">${radiusLabel(r)}</button>`).join('')}
        </div>
        <p class="pempty">Считаем расстояние от вашего местоположения. При выборе радиуса включается фильтр «Рядом».</p>`;
      openSheet(head('Радиус поиска', 'От 500 метров до 5 километров') + `<div class="sheet__body">${body}</div>`, '', document.activeElement);
      return;
    }

    if (kind === 'venue') {
      const all = S.selectEvents({
        filters: state.filters, radiusKm: state.radiusKm, query: state.query, now: state.now,
        userPos: state.userPos, dateFrom: state.dateFrom, dateTo: state.dateTo,
        priceMin: state.priceMin, priceMax: state.priceMax,
      });
      const counts = new Map();
      for (const e of all) counts.set(e.venue_id, (counts.get(e.venue_id) || 0) + 1);

      const rows = S.venues
        .map((v) => ({ v, n: counts.get(v.id) || 0 }))
        .filter(({ v, n }) => n > 0 || state.venueIds.includes(v.id))
        .sort((a, b) => b.n - a.n)
        .map(({ v, n }) => `<label class="xf-venue">
            <input type="checkbox" value="${esc(v.id)}" ${state.venueIds.includes(v.id) ? 'checked' : ''}>
            <span>${esc(v.short_name || v.name)}</span><em>${n}</em>
          </label>`).join('');

      body = `<input class="xf-search" id="xf-venue-search" placeholder="Найти площадку" autocomplete="off">
        <div class="xf-list">${rows || '<p class="pempty">Нет площадок под текущие фильтры</p>'}</div>${actions('venue')}`;
      openSheet(head('Площадка', 'Можно выбрать несколько') + `<div class="sheet__body">${body}</div>`, '', document.activeElement);
      return;
    }

    body = `<div class="xf-row">
        <label>Цена от<input type="number" id="xf-price-min" min="0" max="${PRICE_CAP}" step="50" value="${state.priceMin ?? ''}" placeholder="0"></label>
        <label>Цена до<input type="number" id="xf-price-max" min="0" max="${PRICE_CAP}" step="50" value="${state.priceMax ?? ''}" placeholder="${PRICE_CAP}"></label>
      </div>
      <p class="pempty">Выбрать можно от 0 до ${PRICE_CAP} ₽. Самый дорогой билет в афише сейчас — ${MAX_PRICE} ₽.</p>
      <div class="wizard__options xf-presets">
        <button class="chip" type="button" data-xf-preset="0:300">до 300 ₽</button>
        <button class="chip" type="button" data-xf-preset="0:600">до 600 ₽</button>
        <button class="chip" type="button" data-xf-preset="0:1000">до 1000 ₽</button>
        <button class="chip" type="button" data-xf-preset="0:${PRICE_CAP}">до ${PRICE_CAP} ₽</button>
      </div>${actions('price')}`;
    openSheet(head('По цене', `От 0 до ${PRICE_CAP} ₽`) + `<div class="sheet__body">${body}</div>`, '', document.activeElement);
  }

  function openRouteWizard() {
    const group = (title, options, current, key) => `
      <div class="wizard__group">
        <div class="wizard__label">${title}</div>
        <div class="wizard__options">
          ${options.map((o) => `<button class="chip${current === o.id ? ' is-active' : ''}" type="button"
            data-route-choice="${key}" data-value="${o.id}" aria-pressed="${current === o.id}">${esc(o.label)}</button>`).join('')}
        </div>
      </div>`;

    const html = `
      <div class="venue-head venue-head--compact">
        <div class="venue-top">
          <span class="venue-kind">Планировщик</span>
          <span class="venue-count">2–3 события</span>
        </div>
        <h1 class="venue-title" id="sheet-title">Маршрут на вечер</h1>
        <div class="venue-addr">Выберите бюджет, время и жанр — соберём вечер из афиши Кургана</div>
      </div>
      <div class="sheet__body">
        ${group('Сколько потратить', ROUTE_BUDGETS, routeChoice.budget, 'budget')}
        ${group('Когда', ROUTE_TIMES, routeChoice.time, 'time')}
        ${group('Что смотреть', ROUTE_GENRES, routeChoice.genre, 'genre')}
      </div>`;

    const footer = `<div class="cta-row">
      <button class="btn btn--primary" type="button" data-build-route="1">Собрать маршрут</button>
    </div>`;
    openSheet(html, footer, document.activeElement);
  }

  function openRouteResult() {
    const plan = buildEvening();
    if (!plan) {
      openSheet(`<div class="venue-head venue-head--compact">
          <div class="venue-top"><span class="venue-kind">Планировщик</span></div>
          <h1 class="venue-title" id="sheet-title">Не получилось собрать</h1>
          <div class="venue-addr">Под эти условия не нашлось двух событий подряд. Попробуйте «Без ограничений» или другое время.</div>
        </div>`, '', document.activeElement);
      return;
    }

    const [y, m, d] = plan.day.split('-').map(Number);
    const date = new Date(y, m - 1, d);
    const label = `${S.WEEKDAYS[(date.getDay() + 6) % 7]}, ${d} ${S.MONTHS[m - 1]}`;

    let total = 0;
    let transfer = 0;
    const rows = plan.items.map((e, i) => {
      if (e.price_min != null && !e.is_free) total += e.price_min;
      const venue = S.eventVenue(e);
      let hop = '';
      if (i > 0) {
        const prev = S.eventVenue(plan.items[i - 1]);
        const km = prev && venue ? S.distanceKm(prev, venue) : null;
        if (km != null) {
          transfer += km;
          hop = `<div class="route__hop">${ICON.route}${S.fmtDistance(km)} до следующей площадки</div>`;
        }
      }
      return `${hop}
        <div class="route__row">
          <time>${esc(S.fmtTime(e.date_start))}</time>
          <div>
            <b>${esc(e.title)}</b>
            <span>${esc(S.venueName(e))}${e.price_min != null ? ' · ' + esc(S.priceLabel(e)) : ''}</span>
          </div>
          <button class="btn btn--ghost" type="button" data-event="${esc(e.id)}" aria-label="Открыть событие">${ICON.ticket}</button>
        </div>`;
    }).join('');

    const points = plan.items
      .map((e) => S.eventVenue(e))
      .filter(Boolean)
      .map((v) => `${v.lat},${v.lng}`)
      .join('~');
    const routeUrl = `https://yandex.ru/maps/?rtext=${points}&rtt=pd`;

    const html = `
      <div class="venue-head venue-head--compact">
        <div class="venue-top">
          <span class="venue-kind">Планировщик</span>
          <span class="venue-count">${plan.items.length} события</span>
        </div>
        <h1 class="venue-title" id="sheet-title">${esc(label)}</h1>
        <div class="venue-addr">${total ? `от ${total} ₽` : 'бесплатно'}${transfer ? ` · ${S.fmtDistance(transfer)} между площадками` : ''}</div>
      </div>
      <div class="sheet__body"><div class="route">${rows}</div></div>`;

    const footer = `<div class="cta-row">
      <a class="btn btn--primary" href="${esc(routeUrl)}" target="_blank" rel="noopener noreferrer">${ICON.route}Открыть маршрут</a>
      <button class="btn btn--ghost btn--ghost-wide" type="button" data-route-again="1">Изменить</button>
    </div>`;
    openSheet(html, footer, document.activeElement);
  }

  /* ── Подборки ────────────────────────────────────────── */

  const dayStart = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const daysAhead = (iso, now) => Math.round((dayStart(new Date(iso)) - dayStart(now)) / 86_400_000);
  const isWeekendDate = (iso) => [0, 6].includes(new Date(iso).getDay());

  const COLLECTIONS = [
    { id: 'favs', title: 'Избранное', accent: '#8a2b45', rule: (e) => FAVS.has(e.id) },
    { id: 'weekend', title: 'Выходные', accent: '#2e6f5e', rule: (e) => isWeekendDate(e.date_start) },
    { id: 'free', title: 'Бесплатно', accent: '#2f7a45', rule: (e) => !!e.is_free },
    { id: 'kids', title: 'Для детей', accent: '#b0692e', rule: (e) => eventHasTag(e, 'Детям') },
    { id: 'newyear', title: 'Новый год', accent: '#8a2b45', rule: (e) => eventHasTag(e, 'Новый год') || /новогод|ёлк|елк/i.test(e.title) },
    { id: 'premiere', title: 'Премьеры', accent: '#5b3f9e', rule: (e) => eventHasTag(e, 'Премьера') },
    { id: 'soon', title: 'Ближайшие 7 дней', accent: '#2f4f8a', rule: (e, now) => daysAhead(e.date_start, now) <= 7 },
  ];

  function collectionEvents(col) {
    return S.selectEvents({ filter: 'all', now: state.now })
      .filter((e) => col.rule(e, state.now))
      .sort((a, b) => a.date_start.localeCompare(b.date_start));
  }

  function renderCollections() {
    if (!el.collections) return;
    const cards = COLLECTIONS.map((c) => {
      const n = collectionEvents(c).length;
      if (!n) return '';
      return `<button class="collection" type="button" data-collection="${c.id}" style="--c:${c.accent}">
        <span class="collection__count">${n}</span>
        <span class="collection__title">${esc(c.title)}</span>
        <span class="collection__hint">смотреть →</span>
      </button>`;
    }).join('');

    const route = `<button class="collection collection--route" type="button" data-route="1">
      <span class="collection__badge">ПЛАН</span>
      <span class="collection__title">Маршрут на вечер</span>
      <span class="collection__hint">бюджет · время · жанр →</span>
    </button>`;

    const poster = `<button class="collection collection--poster" type="button" data-poster="1">
      <span class="collection__badge">PNG</span>
      <span class="collection__title">Афиша недели</span>
      <span class="collection__hint">картинка для соцсетей →</span>
    </button>`;

    el.collections.innerHTML = cards + route + poster;
    el.collections.hidden = !cards && !poster;
  }

  function weeklyEvents() {
    const now = state.now;
    return S.selectEvents({ filter: 'all', now })
      .filter((e) => { const d = daysAhead(e.date_start, now); return d >= 0 && d <= 6; })
      .sort((a, b) => a.date_start.localeCompare(b.date_start));
  }

  function drawWeeklyPoster() {
    const events = weeklyEvents().slice(0, 5);
    const W = 1080;
    const H = 1350;
    const canvas = document.createElement('canvas');
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext('2d');

    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, '#141a2c');
    bg.addColorStop(1, '#2f3a68');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    ctx.fillStyle = 'rgba(255,255,255,.08)';
    ctx.beginPath();
    ctx.arc(W - 120, 120, 260, 0, Math.PI * 2);
    ctx.fill();

    const start = new Date(state.now);
    const end = new Date(start);
    end.setDate(start.getDate() + 6);
    const fmt = (d) => `${d.getDate()} ${S.MONTHS[d.getMonth()]}`;
    const range = `${fmt(start)} — ${fmt(end)}`;

    ctx.fillStyle = '#9fb0ff';
    ctx.font = '600 34px system-ui, -apple-system, Segoe UI, sans-serif';
    ctx.fillText('АФИША · КУРГАН', 80, 130);

    ctx.fillStyle = '#ffffff';
    ctx.font = '800 78px system-ui, -apple-system, Segoe UI, sans-serif';
    ctx.fillText('Что смотреть', 80, 235);
    ctx.fillText('на этой неделе', 80, 320);

    ctx.fillStyle = '#c9d2f5';
    ctx.font = '500 38px system-ui, -apple-system, Segoe UI, sans-serif';
    ctx.fillText(range, 80, 385);

    let y = 470;
    events.forEach((e, i) => {
      ctx.fillStyle = 'rgba(255,255,255,.07)';
      ctx.beginPath();
      ctx.roundRect(72, y - 46, W - 144, 132, 26);
      ctx.fill();

      ctx.fillStyle = ['#8ea2ff', '#8ee0b8', '#ffb37a', '#f39ac0', '#b9a4ff'][i % 5];
      ctx.font = '700 30px system-ui, -apple-system, Segoe UI, sans-serif';
      ctx.fillText(S.fmtDayShort(e.date_start) + ' · ' + S.fmtTime(e.date_start), 104, y);

      ctx.fillStyle = '#ffffff';
      ctx.font = '700 40px system-ui, -apple-system, Segoe UI, sans-serif';
      const title = e.title.length > 40 ? e.title.slice(0, 38) + '…' : e.title;
      ctx.fillText(title, 104, y + 52);

      ctx.fillStyle = '#b9c3e8';
      ctx.font = '500 28px system-ui, -apple-system, Segoe UI, sans-serif';
      const meta = `${S.venueName(e)}${e.price_min != null ? ' · ' + S.priceLabel(e) : ''}`;
      ctx.fillText(meta.length > 46 ? meta.slice(0, 44) + '…' : meta, 104, y + 92);

      y += 146;
    });

    if (!events.length) {
      ctx.fillStyle = '#c9d2f5';
      ctx.font = '600 40px system-ui, -apple-system, Segoe UI, sans-serif';
      ctx.fillText('На этой неделе событий пока нет', 80, 560);
    }

    ctx.fillStyle = '#9fb0ff';
    ctx.font = '600 30px system-ui, -apple-system, Segoe UI, sans-serif';
    ctx.fillText(location.host + ' · афиша и карта Кургана', 80, H - 90);

    return canvas;
  }

  function openWeeklyPoster() {
    const canvas = drawWeeklyPoster();
    const dataUrl = canvas.toDataURL('image/png');
    const html = `
      <div class="venue-head venue-head--compact">
        <div class="venue-top">
          <span class="venue-kind">Подборка</span>
          <span class="venue-count">1080 × 1350</span>
        </div>
        <h1 class="venue-title" id="sheet-title">Афиша недели</h1>
        <div class="venue-addr">Готовая картинка для ВК, Telegram и сторис</div>
      </div>
      <div class="sheet__body"><img class="poster-preview" src="${dataUrl}" alt="Афиша недели"></div>`;

    const footer = `<div class="cta-row">
      <a class="btn btn--primary" href="${dataUrl}" download="afisha-kurgan-week.png">Скачать PNG</a>
      <button class="btn btn--ghost btn--ghost-wide" type="button" data-share-poster="1">${ICON.share}Поделиться</button>
    </div>`;
    openSheet(html, footer, document.activeElement);
    posterCanvas = canvas;
  }

  let posterCanvas = null;

  async function sharePoster() {
    if (!posterCanvas) return;
    try {
      const blob = await new Promise((res) => posterCanvas.toBlob(res, 'image/png'));
      const file = new File([blob], 'afisha-kurgan-week.png', { type: 'image/png' });
      if (navigator.canShare && navigator.canShare({ files: [file] })) {
        await navigator.share({ files: [file], title: 'Афиша недели · Курган' });
        return;
      }
    } catch (_) { /* ниже — запасной вариант */ }
    toast('Картинку можно скачать кнопкой рядом');
  }

  function openCollection(col) {
    const events = collectionEvents(col);
    const groups = S.groupByDay(events, state.now, { expandPeriods: true });
    const body = events.length
      ? groups.map((g) => `
        <section class="venue-day">
          <header class="day-head"><h2>${esc(g.label)}</h2><span>${esc(g.date)}</span><em>${g.items.length}</em></header>
          ${g.items.map((e) => cardHTML(e)).join('')}
        </section>`).join('')
      : '<p class="desc">В этой подборке пока пусто.</p>';

    const html = `
      <div class="venue-head venue-head--compact">
        <div class="venue-top">
          <span class="venue-kind" style="color:${col.accent}">подборка</span>
          <span class="venue-count">${events.length} ${S.plural(events.length, 'событие', 'события', 'событий')}</span>
        </div>
        <h1 class="venue-title" id="sheet-title">${esc(col.title)}</h1>
        <div class="venue-addr">Собрано вручную из афиши Кургана</div>
      </div>
      <div class="sheet__body sheet__body--venue">${body}</div>`;

    const footer = `<div class="cta-row">
      <button class="btn btn--primary" type="button" data-share-collection="${col.id}">${ICON.share}Поделиться подборкой</button>
    </div>`;
    openSheet(html, footer, document.activeElement);
  }

  function emptyHTML() {
    if (state.query) {
      return `<div class="empty"><b>Ничего не нашлось</b><p>Попробуйте другое слово — например, «балет», «орган» или «Гулливер».</p>
        <button class="btn btn--ghost btn--ghost-wide" type="button" data-reset-filters="1">Сбросить фильтры</button></div>`;
    }
    if (state.filters.length > 0 || state.tag) {
      return `<div class="empty"><b>Под выбранные фильтры пусто</b><p>Снимите часть условий — например, «Бесплатно» или метку.</p>
        <button class="btn btn--ghost btn--ghost-wide" type="button" data-reset-filters="1">Сбросить фильтры</button></div>`;
    }
    if (state.filters.includes('near') && !state.userPos) {
      return `<div class="empty"><b>Нужна геолокация</b><p>Разрешите доступ к местоположению, чтобы отсортировать события по расстоянию.</p></div>`;
    }
    if (state.filters.includes('free')) {
      return `<div class="empty"><b>Бесплатных событий пока нет</b><p>Обычно это виртуальные концертные залы и открытые лекции — они появляются в афише не каждый день.</p></div>`;
    }
    return `<div class="empty"><b>На этот период пусто</b><p>Попробуйте снять фильтр — в афише есть события на весь декабрь.</p></div>`;
  }

  /* ── Карта ───────────────────────────────────────────── */

  function initMap() {
    if (!window.L) {
      el.mapPane.innerHTML = '<div class="empty"><b>Карта не загрузилась</b><p>Проверьте соединение — список событий работает и без неё.</p></div>';
      return;
    }
    AfishaMap.init($('#map'), S.venues, {
      onVenueClick: (id) => navigate(`#/venue/${id}`),
      onEventClick: (id) => navigate(`#/event/${id}`),
    });
    const counts = countsForMap();
    AfishaMap.updateCounts(counts);
    // стартуем на площадках, где есть афиша: пустые площадки не должны уводить камеру
    const active = S.venues.filter((v) => (counts.get(v.id) || 0) > 0);
    AfishaMap.fit(active.length ? active : S.venues);
    syncMap();
  }

  function syncMap() {
    if (!window.L || !window.AfishaMap) return;
    const extraActive = !!(state.dateFrom || state.dateTo || state.venueIds.length ||
      state.priceMin != null || state.priceMax != null);
    AfishaMap.updateCounts(countsForMap(), { hideZero: state.filters.length > 0 || !!state.tag || extraActive });
    AfishaMap.setMode(state.mapMode);
    if (state.mapMode === 'events') {
      const all = currentEvents().filter((e) => S.eventVenue(e));
      // на карте — события, которые идут сегодня; если сегодня пусто — ближайший будущий день
      const todayKey = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Yekaterinburg' });
      const activeOn = (e, key) => {
        const start = (e.date_start || '').slice(0, 10);
        const end = (e.date_end || e.date_start || '').slice(0, 10);
        return start <= key && key <= end;
      };
      let dayKey = todayKey;
      let dayEvents = all.filter((e) => activeOn(e, dayKey));
      if (!dayEvents.length) {
        const future = all.map((e) => (e.date_start || '').slice(0, 10)).filter((k) => k >= todayKey).sort();
        if (future.length) {
          dayKey = future[0];
          dayEvents = all.filter((e) => activeOn(e, dayKey));
        }
      }
      state.mapDay = dayKey;
      AfishaMap.setEvents(dayEvents.map((e) => ({
        ...e,
        venue: S.eventVenue(e),
        time: S.eventTime(e).replace(/^ежедневно\s*/i, ''),
      })), (id) => navigate(`#/event/${id}`));
    }
    if (el.btnPins) {
      el.btnPins.textContent = state.mapMode === 'events' ? 'Площадки' : 'События';
      el.btnPins.setAttribute('aria-pressed', String(state.mapMode === 'events'));
    }
  }

  function refreshMap() {
    if (!window.L || !window.AfishaMap) return;
    syncMap();
  }

  /* ── Маршрутизация ───────────────────────────────────── */

  function setView(view, opts = {}) {
    state.view = view;
    const appEl = document.querySelector('.app');
    if (appEl) appEl.classList.toggle('map-mode', view === 'map');
    el.mapPane.classList.toggle('is-active', view === 'map');
    el.listPane.classList.toggle('is-active', view === 'list');
    if (el.calendarPane) el.calendarPane.classList.toggle('is-active', view === 'calendar');
    if (el.profilePane) el.profilePane.classList.toggle('is-active', view === 'profile');
    el.tabs.forEach((t) => t.setAttribute('aria-selected', String(t.dataset.view === view)));
    renderMenu();
    // подборки показываем только в списке: на карте важен каждый пиксель
    if (el.collections) el.collections.hidden = view !== 'list' || !el.collections.children.length;
    // сортировка относится к списку — в календаре и кабинете не нужна
    if (el.sorts) el.sorts.hidden = view === 'calendar' || view === 'profile';
    // на экране кабинета фильтры и метки не нужны вовсе
    const showFilters = view !== 'profile';
    if (el.filters) el.filters.hidden = !showFilters;
    if (el.tags) el.tags.hidden = !showFilters;
    if (el.radius) el.radius.hidden = !showFilters || !state.filters.includes('near');
    renderChips();
  renderToolbar();
    if (view === 'map') {
      AfishaMap.invalidate();
    } else if (view === 'calendar') {
      renderCalendar();
    } else if (view === 'profile') {
      renderProfile();
    } else if (!opts.silent) {
      el.list.scrollTop = 0;
    }
  }

  function parseHash() {
    const hash = location.hash.replace(/^#\/?/, '');
    const [route, param] = hash.split('/');
    if (route === 'event' && param) return { name: 'event', id: decodeURIComponent(param) };
    if (route === 'venue' && param) return { name: 'venue', id: decodeURIComponent(param) };
    if (route === 'list') return { name: 'list' };
    if (route === 'calendar') return { name: 'calendar' };
    if (route === 'profile') return { name: 'profile' };
    return { name: 'map' };
  }

  function navigate(hash, { replace = false } = {}) {
    if (replace) history.replaceState(null, '', hash);
    else location.hash = hash;
    if (replace) applyRoute();
  }

  function applyRoute() {
    const r = parseHash();
    if (r.name === 'event') {
      const e = S.findEvent(r.id);
      if (e) {
        setView(state.view, { silent: true });
        openEventSheet(e);
        return;
      }
    }
    if (r.name === 'venue') {
      const v = S.venueById(r.id);
      if (v) {
        setView(state.view, { silent: true });
        openVenueSheet(v);
        return;
      }
    }
    if (r.name === 'list') setView('list');
    else if (r.name === 'calendar') setView('calendar');
    else if (r.name === 'profile') setView('profile');
    else setView('map');
    closeSheet({ restoreHash: false });
  }

  window.addEventListener('hashchange', applyRoute);
  window.addEventListener('resize', sizeGridCards);
  document.addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-desc-toggle]');
    if (!btn) return;
    const box = btn.closest('.desc-box');
    if (!box) return;
    const open = box.classList.toggle('is-open');
    btn.textContent = open ? 'Свернуть описание' : 'Развернуть описание';
  });
  document.addEventListener('click', (ev) => {
    const make = ev.target.closest('[data-friend-make]');
    if (make) {
      ensureSyncCode().then(() => openFriendsSheet()).catch(() => toast('Не удалось создать код — проверьте интернет'));
      return;
    }
    const del = ev.target.closest('[data-friend-del]');
    if (del) {
      FRIENDS.delete(del.dataset.friendDel);
      writeSet(FRIENDS_KEY, FRIENDS);
      loadFriends();
      toast('Друг удалён');
      return;
    }
    const copy = ev.target.closest('[data-friend-copy]');
    if (copy) {
      const link = copy.dataset.friendCopy;
      if (navigator.clipboard) navigator.clipboard.writeText(link).then(() => toast('Ссылка скопирована')).catch(() => toast(link));
      else toast(link);
    }
  });
  document.addEventListener('submit', async (ev) => {
    if (ev.target && ev.target.id === 'friend-form') {
      ev.preventDefault();
      const code = ev.target.code.value;
      await addFriend(code);
      return;
    }
  });
  document.addEventListener('submit', async (ev) => {
    const form = ev.target;
    if (!form || form.id !== 'suggest-form') return;
    ev.preventDefault();
    const authorName = form.author_name.value.trim();
    const contact = form.author_contact.value.trim();
    const payload = {
      title: form.title.value.trim(),
      date_start: `${form.date.value}T${form.time.value}:00+05:00`,
      venue_id: form.venue_id.value,
      description: form.description.value.trim(),
      ticket_url: form.ticket_url.value.trim(),
      author_name: authorName,
      author_contact: contact,
    };
    const button = form.querySelector('button[type="submit"]');
    if (button) button.disabled = true;
    try {
      const res = await fetch('/admin/api/suggest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'не удалось отправить');
      saveSuggestAuthor(authorName, contact);
      closeSheet();
      toast('Спасибо! Заявка ушла редактору');
    } catch (err) {
      if (button) button.disabled = false;
      toast('Ошибка: ' + err.message, 5000);
    }
  });
  document.querySelector('.tabbar')?.addEventListener('click', closeFilterPanel);
  document.querySelector('#pane-map')?.addEventListener('click', (ev) => {
    if (!ev.target.closest('.leaflet-marker-icon')) closeFilterPanel();
  });
  document.addEventListener('map:blank-click', closeFilterPanel);

  /* ── Шторка ──────────────────────────────────────────── */

  function openSheet(html, footerHTML, trigger) {
    el.sheet.classList.remove('sheet--poster');
    state.lastTrigger = trigger || document.activeElement;
    el.sheetContent.innerHTML = html;
    el.sheetContent.scrollTop = 0;
    el.footer.innerHTML = footerHTML || '';
    el.footer.hidden = !footerHTML;
    el.backdrop.classList.add('is-open');
    el.backdrop.setAttribute('aria-hidden', 'false');
    el.sheet.style.transform = '';
    setTimeout(() => el.sheetClose.focus({ preventScroll: true }), 60);
  }

  function closeSheet({ restoreHash = true } = {}) {
    if (!el.backdrop.classList.contains('is-open')) return;
    el.backdrop.classList.remove('is-open');
    el.backdrop.setAttribute('aria-hidden', 'true');
    el.sheet.classList.remove('sheet--poster');
    el.footer.hidden = true;
    el.footer.innerHTML = '';
    const base = state.view === 'list' ? '#/list' : '#/map';
    if (restoreHash && location.hash && location.hash !== base) history.pushState(null, '', base);
    if (state.lastTrigger && state.lastTrigger.focus) {
      try { state.lastTrigger.focus({ preventScroll: true }); } catch (_) { /* noop */ }
    }
  }

  function metaGrid(e) {
    const v = S.eventVenue(e);
    const dateLabel = S.fmtLongDateRange(e);
    return `<div class="meta-grid">
      <div class="meta-item"><span>Когда</span><b>${esc(dateLabel)}</b></div>
      <div class="meta-item"><span>Где</span><b>${esc(v ? v.short_name : '')}${e.hall ? ' · ' + esc(e.hall) : ''}</b></div>
      <div class="meta-item"><span>Билет</span><b>${esc(S.priceRange(e))}</b></div>
      <div class="meta-item"><span>Возраст</span><b>${esc(e.age_limit || 'без ограничений')}</b></div>
    </div>`;
  }

  function sourceLabel(e) {
    const names = { filarmonia: 'Курганская филармония', drama: 'Курганский театр драмы', gulliver: 'Театр кукол «Гулливер»' };
    return names[e.source] || e.source;
  }

  function performersHTML(e) {
    const list = Array.isArray(e.performers) ? e.performers.filter((p) => p && p.name) : [];
    if (!list.length) return '';
    return `<div class="desc-box performers">
      <div class="desc-box__label">Исполнители</div>
      ${list.map((p) => `<div class="performer">
        <b>${esc(p.name)}</b>
        ${p.role ? `<span class="performer__role">${esc(p.role)}</span>` : ''}
        ${p.genre ? `<span class="performer__genre">${esc(p.genre)}</span>` : ''}
        ${p.note ? `<p>${esc(p.note)}</p>` : ''}
      </div>`).join('')}
    </div>`;
  }

  function descBoxHTML(e) {
    const long = (e.description || '').length > 700;
    return `<div class="desc-box${long ? ' desc-box--collapsible' : ''}">
      <div class="desc-box__label">Описание</div>
      <p class="desc">${esc(e.description)}</p>
      ${long ? '<button class="desc-toggle" type="button" data-desc-toggle>Развернуть описание</button>' : ''}
    </div>`;
  }

  function eventFootnoteHTML(e, venue) {
    const rows = [];
    const organizer = e.organizer || (venue && venue.name);
    if (organizer) rows.push(['Организатор', organizer]);
    if (e.organizer_inn) rows.push(['ИНН / ОГРН', e.organizer_inn]);
    if (e.organizer_address) rows.push(['Юридический адрес', e.organizer_address]);
    const names = (e.performers || []).map((p) => p && p.name).filter(Boolean);
    if (names.length) rows.push(['Исполнитель', names.join(', ')]);
    if (!rows.length) return '';
    return `<div class="event-legal">
      ${rows.map(([label, value]) => `<div class="event-legal__row"><span>${esc(label)}</span><b>${esc(value)}</b></div>`).join('')}
    </div>`;
  }

  function openEventSheet(e) {
    const v = S.eventVenue(e);
    const img = e.image_url
      ? `<img src="${esc(e.image_url)}" alt="" referrerpolicy="no-referrer"
             onload="this.parentElement.classList.toggle('hero--square', this.naturalHeight < this.naturalWidth * 1.15)"
             onerror="this.remove()">`
      : '';
    const tags = (e.tags || []).map((t) => {
      const cls = t === 'Бесплатно' ? 'tag tag--ok' : t === 'Премьера' ? 'tag tag--warm' : 'tag';
      return `<span class="${cls}">${esc(t)}</span>`;
    }).join('');

    const html = `
      <div class="poster-bar">
        <button class="hero__fav" type="button" data-fav="${esc(e.id)}" aria-pressed="${FAVS.has(e.id)}"
          aria-label="${FAVS.has(e.id) ? 'Убрать из избранного' : 'Добавить в избранное'}"
          title="${FAVS.has(e.id) ? 'В избранном' : 'В избранное'}">${ICON.flag}</button>
      </div>
      <div class="hero">
        ${img}<div class="hero__shade"></div>
        <div class="hero__top">
          <span class="badge">${esc(e.genre)}</span>
          ${e.age_limit ? `<span class="badge">${esc(e.age_limit)}</span>` : ''}
          ${e.is_free ? '<span class="badge">Вход свободный</span>' : ''}
        </div>
        <div class="hero__bottom">
          <h1 class="hero__title" id="sheet-title">${esc(e.title)}</h1>
        </div>
      </div>
      <div class="sheet__body">
        ${tags ? `<div class="tagline" style="margin-bottom:12px">${tags}</div>` : ''}
        <div class="section-label">Информация</div>
        ${metaGrid(e)}
        ${performersHTML(e)}
        ${e.district ? `<div class="district-box"><span>Муниципальный округ</span><b>${esc(e.district)}</b></div>` : ''}
        ${e.description ? descBoxHTML(e) : ''}
        <div class="friends-going" data-friends-going="${esc(e.id)}" hidden></div>
        <div class="section-label">Дополнительно</div>
        <div class="rows">
          <button class="row row--link" type="button" data-venue="${esc(e.venue_id)}">
            ${ICON.pin}<span>Площадка</span><b>${esc(v ? v.address : '')} →</b>
          </button>
          <button class="row row--link" type="button" data-share="${esc(e.id)}">
            ${ICON.share}<span>Поделиться</span><b>Ссылка →</b>
          </button>
          <a class="row row--link" href="${esc(e.source_url)}" target="_blank" rel="noopener noreferrer">
            ${ICON.globe}<span>Источник</span><b>${esc(sourceLabel(e))} →</b>
          </a>
        </div>
        <p class="source-note">
          Данные собраны с сайта площадки${e.ticket_partner ? ` · продажи ведёт <b>${esc(e.ticket_partner)}</b>` : ''}.
          Актуальные цены, схема зала и наличие мест — на стороне партнёра. Приложение не продаёт билеты и не берёт комиссию.
        </p>
        ${eventFootnoteHTML(e, v)}
      </div>`;

    const footer = `<div class="cta-row">
      ${e.ticket_url
        ? `<a class="btn btn--primary" href="${esc(e.ticket_url)}" target="_blank" rel="noopener noreferrer" data-track-click="${esc(e.id)}">${ICON.ticket}Купить билет</a>`
        : `<a class="btn btn--primary" href="${esc(e.source_url)}" target="_blank" rel="noopener noreferrer" data-track-click="${esc(e.id)}">${ICON.ticket}Уточнить на сайте</a>`}
      <button class="btn btn--ghost cta-going" type="button" data-going="${esc(e.id)}"
        aria-pressed="${GOING.has(e.id)}" aria-label="${GOING.has(e.id) ? 'Отменить «я иду»' : 'Отметить «я иду»'}">
        ${ICON.check}<span>${GOING.has(e.id) ? 'Иду' : 'Я иду'}</span>
      </button>
      <a class="btn btn--ghost btn--ghost-wide" href="${esc((v && v.route_url) || '#')}" target="_blank" rel="noopener noreferrer" aria-label="Построить маршрут">${ICON.route}Маршрут</a>
    </div>`;

    openSheet(html, footer, document.activeElement);
    el.sheet.classList.add('sheet--poster');
    updateFriendsUI();
    loadFriends();
    track('view', e.id);
    rememberView(e.id);
    loadGoingCounts();
    if (location.hash !== `#/event/${e.id}`) history.pushState(null, '', `#/event/${e.id}`);
  }

  function venueCardHTML(e) {
    const price = e.is_free ? 'Бесплатно' : (e.price_min != null ? `от ${e.price_min} ₽` : '');
    const poster = e.image_url
      ? `<img src="${esc(e.image_url)}" alt="" loading="lazy" referrerpolicy="no-referrer"
             onload="this.parentElement.classList.toggle('ev-card__poster--square', this.naturalHeight < this.naturalWidth * 1.15)"
             onerror="this.remove()">`
      : `<span class="ev-card__fallback">${esc(e.title)}</span>`;
    return `<button class="ev-card" type="button" data-event="${esc(e.id)}">
      <span class="ev-card__poster">${poster}</span>
      <span class="ev-card__body">
        <span class="ev-card__time">${esc(S.eventTime(e))}${e.hall ? ' · ' + esc(e.hall) : ''}</span>
        <span class="ev-card__title">${esc(e.title)}</span>
        ${price ? `<span class="ev-card__price">${esc(price)}</span>` : ''}
      </span>
    </button>`;
  }

  function filtersActive() {
    return state.filters.length > 0 || !!state.tag || !!state.query ||
      !!(state.dateFrom || state.dateTo) || state.venueIds.length > 0 ||
      state.priceMin != null || state.priceMax != null;
  }

  function openVenueSheet(v) {
    const all = S.venueEvents(v.id, state.now);
    const filtered = currentEvents().filter((e) => e.venue_id === v.id);
    const active = filtersActive();
    const events = active ? filtered : all;
    const venueSingleDay = state.dateFrom && state.dateTo && state.dateFrom === state.dateTo;
    const groups = S.groupByDay(events, state.now, {
      expandPeriods: !venueSingleDay && !state.filters.includes('today'),
      from: state.dateFrom,
      to: state.dateTo,
    });
    const countLabel = events.length
      ? `${events.length} ${S.plural(events.length, 'событие', 'события', 'событий')}`
      : 'нет событий';

    const head = `
      <div class="venue-head venue-head--compact">
        <div class="venue-top">
          <span class="venue-kind">${esc(v.kind_label)}</span>
          <span class="venue-count">${esc(countLabel)}</span>
        </div>
        <h1 class="venue-title" id="sheet-title">${esc(v.name)}</h1>
        <div class="venue-addr">${esc(v.address)}</div>
        ${v.hours ? `<p class="venue-hours">Часы работы: ${esc(v.hours)}</p>` : ''}
        ${v.office_hours ? `<p class="venue-office">${esc(v.office_hours)}</p>` : ''}
        ${v.temporarily_closed ? '<p class="venue-note">Площадка временно закрыта — события появятся после открытия.</p>' : ''}
        <div class="venue-contacts">
          ${v.phone ? `<a href="tel:${esc(v.phone.replace(/[^\d+]/g, ''))}">${ICON.phone}${esc(v.phone)}</a>` : ''}
          ${v.site_url ? `<a href="${esc(v.site_url)}" target="_blank" rel="noopener noreferrer">${ICON.globe}Сайт</a>` : ''}
        </div>
      </div>`;

    const body = events.length
      ? `${active ? '<p class="venue-note">Показаны события под ваши фильтры.</p>' : ''}${groups.map((g) => `
        <section class="venue-day">
          <header class="day-head"><h2>${esc(g.label)}</h2><span>${esc(g.date)}</span><em>${g.items.length}</em></header>
          <div class="venue-grid">${g.items.map(venueCardHTML).join('')}</div>
        </section>`).join('')}`
      : active
        ? `<p class="desc venue-empty">Под выбранные фильтры на этой площадке ничего нет — всего событий: ${all.length}.</p>
           <p class="venue-empty"><button class="btn btn--ghost btn--ghost-wide" type="button" data-reset-filters="1">Сбросить фильтры</button></p>`
        : '<p class="desc venue-empty">Афиша площадки пока не собрана — откройте сайт, чтобы посмотреть анонсы.</p>';

    const footer = `<div class="cta-row">
      <a class="btn btn--primary" href="${esc(v.route_url)}" target="_blank" rel="noopener noreferrer">${ICON.route}Построить маршрут</a>
      ${v.site_url ? `<a class="btn btn--ghost btn--ghost-wide" href="${esc(v.site_url)}" target="_blank" rel="noopener noreferrer" aria-label="Открыть сайт площадки">${ICON.globe}Сайт</a>` : ''}
    </div>`;

    openSheet(`${head}<div class="sheet__body sheet__body--venue">${body}</div>`, footer, document.activeElement);
    if (location.hash !== `#/venue/${v.id}`) history.pushState(null, '', `#/venue/${v.id}`);
  }

  /* ── Действия ────────────────────────────────────────── */

  function toast(msg, ms = 2400) {
    el.toast.textContent = msg;
    el.toast.classList.add('is-visible');
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.toast.classList.remove('is-visible'), ms);
  }

  async function shareEvent(id) {
    const e = S.findEvent(id);
    if (!e) return;
    const url = `${location.origin}${location.pathname}#/event/${e.id}`;
    const text = `${e.title} · ${S.fmtLongDate(e.date_start)} · ${S.venueName(e)}`;
    if (navigator.share) {
      try {
        await navigator.share({ title: e.title, text, url });
        return;
      } catch (err) {
        if (err && err.name === 'AbortError') return;
      }
    }
    try {
      await navigator.clipboard.writeText(`${text}\n${url}`);
      toast('Ссылка скопирована');
    } catch (_) {
      toast('Скопируйте адрес из строки браузера');
    }
  }

  function locate({ silent = false } = {}) {
    if (!navigator.geolocation) {
      if (!silent) toast('Браузер не поддерживает геолокацию');
      return;
    }
    el.btnGeo.classList.add('is-busy');
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        el.btnGeo.classList.remove('is-busy');
        state.userPos = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        AfishaMap.showUser(state.userPos);
        if (!state.filters.includes('near')) state.filters = [...state.filters, 'near'];
        applyFilters();
        if (!silent) toast(`Считаем расстояние от вас · радиус ${state.radiusKm} км`);
      },
      () => {
        el.btnGeo.classList.remove('is-busy');
        if (!silent) toast('Не получилось определить местоположение');
      },
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 },
    );
  }

  /* ── События интерфейса ──────────────────────────────── */

  function onTagClick(ev) {
    const tagBtn = ev.target.closest('[data-tag]');
    if (!tagBtn) return;
    const id = tagBtn.dataset.tag;
    state.tag = state.tag === id ? null : id;
    // метка влияет на все экраны: список, календарь и карту
    applyFilters();
  }

  el.tags?.addEventListener('click', onTagClick);

  function renderPlaces() {
    if (!el.places) return;
    const base = S.selectEvents({
      filters: state.filters, radiusKm: state.radiusKm, query: state.query, now: state.now,
      userPos: state.userPos, dateFrom: state.dateFrom, dateTo: state.dateTo,
      venueIds: state.venueIds, priceMin: state.priceMin, priceMax: state.priceMax,
    }).filter((e) => !state.tag || eventHasTag(e, state.tag));

    el.places.innerHTML = PLACE_GROUPS.map((g) => {
      const n = base.filter((e) => g.kinds.includes(eventPlaceKind(e))).length;
      if (!n && state.placeKind !== g.id) return '';
      return `<button class="chip" type="button" data-place="${g.id}"
        aria-pressed="${state.placeKind === g.id}">${esc(g.label)}<span class="count">${n}</span></button>`;
    }).join('');
  }

  function onPlaceClick(ev) {
    const btn = ev.target.closest('[data-place]');
    if (!btn) return;
    state.placeKind = state.placeKind === btn.dataset.place ? null : btn.dataset.place;
    applyFilters();
  }

  function applyFilters() {
    renderChips();
    renderToolbar();
    renderMenu();
    renderPlaces();
    renderList();
    renderCalendar();
    refreshMap();
  }

  const onFilterClick = (ev) => {
    const clear = ev.target.closest('[data-clear-filter]');
    if (clear) {
      state.filters = state.filters.filter((f) => f !== clear.dataset.clearFilter);
      applyFilters();
      return;
    }

    const extraBtn = ev.target.closest('[data-extra]');
    if (extraBtn) {
      openExtra(extraBtn.dataset.extra);
      return;
    }

    const radiusBtn = ev.target.closest('[data-radius]');
    if (radiusBtn) {
      state.radiusKm = Number(radiusBtn.dataset.radius);
      applyFilters();
      return;
    }

    const chip = ev.target.closest('[data-filter]');
    if (!chip || chip.disabled) return;
    const id = chip.dataset.filter;

    if (id === 'all') {
      state.filters = [];
      state.tag = null;
      state.placeKind = null;
      applyFilters();
      return;
    }

    if (state.filters.includes(id)) {
      state.filters = state.filters.filter((f) => f !== id);
    } else {
      state.filters = [...state.filters, id];
    }

    if (id === 'near' && state.filters.includes('near') && !state.userPos) {
      locate();
    }

    applyFilters();
  };

  el.filters?.addEventListener('click', onFilterClick);
  el.places?.addEventListener('click', onPlaceClick);

  el.sortSelect?.addEventListener('change', () => {
    state.sort = el.sortSelect.value;
    renderList();
  });
  el.radius?.addEventListener('click', onFilterClick);

  el.sorts?.addEventListener('click', (ev) => {
    const clear = ev.target.closest('[data-clear-menu]');
    if (clear) {
      const key = clear.dataset.clearMenu;
      if (key === 'date') { state.dateFrom = null; state.dateTo = null; }
      if (key === 'venue') { state.venueIds = []; }
      if (key === 'price') { state.priceMin = null; state.priceMax = null; }
      if (key === 'radius') { state.filters = state.filters.filter((f) => f !== 'near'); }
      applyFilters();
      return;
    }
    const btn = ev.target.closest('[data-menu]');
    if (!btn) return;
    openExtra(btn.dataset.menu);
  });

  el.collections?.addEventListener('click', (ev) => {
    if (ev.target.closest('[data-poster]')) {
      openWeeklyPoster();
      return;
    }
    if (ev.target.closest('[data-route]')) {
      openRouteWizard();
      return;
    }
    const btn = ev.target.closest('[data-collection]');
    if (!btn) return;
    const col = COLLECTIONS.find((c) => c.id === btn.dataset.collection);
    if (col) openCollection(col);
  });

  el.sheetContent.addEventListener('click', (ev) => {
    if (ev.target.closest('[data-share-poster]')) {
      sharePoster();
      return;
    }

    const choice = ev.target.closest('[data-route-choice]');
    if (choice) {
      routeChoice[choice.dataset.routeChoice] = choice.dataset.value;
      const siblings = choice.parentElement.querySelectorAll('[data-route-choice]');
      siblings.forEach((b) => b.setAttribute('aria-pressed', String(b === choice)));
      return;
    }

    const shareBtn = ev.target.closest('[data-share-collection]');
    if (!shareBtn) return;
    const col = COLLECTIONS.find((c) => c.id === shareBtn.dataset.shareCollection);
    if (!col) return;
    const events = collectionEvents(col).slice(0, 6);
    const text = `${col.title} · Афиша Кургана\n` + events.map((e) => `${S.fmtDayShort(e.date_start)} ${S.eventTime(e)} — ${e.title}`).join('\n');
    const url = `${location.origin}${location.pathname}`;
    if (navigator.share) {
      navigator.share({ title: col.title, text, url }).catch(() => {});
    } else {
      navigator.clipboard?.writeText(`${text}\n${url}`).then(() => toast('Скопировано'), () => toast('Не удалось скопировать'));
    }
  });

  el.btnPins?.addEventListener('click', () => {
    state.mapMode = state.mapMode === 'events' ? 'venues' : 'events';
    syncMap();
    if (state.mapMode === 'events') {
      const day = state.mapDay ? S.fmtDayShort(`${state.mapDay}T12:00:00+05:00`) : null;
      toast(day ? `Метки на ${day}` : 'На карте — события ближайшего дня');
    } else {
      toast('На карте — площадки');
    }
  });

  el.tabs.forEach((tab) => tab.addEventListener('click', () => {
    const view = tab.dataset.view;
    if (view === 'list') navigate('#/list');
    else if (view === 'calendar') navigate('#/calendar');
    else if (view === 'profile') navigate('#/profile');
    else navigate('#/map');
    setView(view);
  }));

  el.calendar?.addEventListener('click', (ev) => {
    const modeBtn = ev.target.closest('[data-cal-mode]');
    if (modeBtn) {
      calMode = modeBtn.dataset.calMode === 'week' ? 'week' : 'month';
      if (calMode === 'week') calCursor = weekStart(state.now);
      else calCursor = new Date(calCursor.getFullYear(), calCursor.getMonth(), 1);
      try { localStorage.setItem('afisha-cal-mode', calMode); } catch (_) { /* noop */ }
      renderCalendar();
      return;
    }
    const nav = ev.target.closest('[data-cal]');
    if (nav) {
      if (calMode === 'week') {
        calCursor = addDays(weekStart(calCursor), 7 * Number(nav.dataset.cal));
      } else {
        calCursor = new Date(calCursor.getFullYear(), calCursor.getMonth() + Number(nav.dataset.cal), 1);
      }
      renderCalendar();
      return;
    }
    const day = ev.target.closest('[data-day]');
    if (day && !day.disabled) openDaySheet(day.dataset.day);
  });

  el.btnSearch.addEventListener('click', () => {
    const open = el.searchBar.classList.toggle('is-open');
    el.btnSearch.setAttribute('aria-expanded', String(open));
    el.btnSearch.classList.toggle('is-active', open);
    if (open) el.searchInput.focus();
    else { el.searchInput.value = ''; state.query = ''; renderChips(); renderList(); refreshMap(); }
  });

  let searchTimer = null;
  el.searchInput.addEventListener('input', () => {
    clearTimeout(searchTimer);
    const value = el.searchInput.value;
    searchTimer = setTimeout(() => {
      state.query = value.trim();
      applyFilters();
    }, 140);
  });

  document.addEventListener('change', (ev) => {
    const remind = ev.target.closest('[data-remind]');
    if (!remind) return;
    const prefs = remindPrefs();
    prefs[remind.dataset.remind] = remind.checked;
    saveRemindPrefs(prefs);
    pushPrefsUpdate();
    toast(remind.checked ? 'Напоминание включено' : 'Напоминание выключено');
  });

  document.addEventListener('click', (ev) => {
    const themeBtn = ev.target.closest('#btn-theme');
    if (themeBtn) {
      setTheme(effectiveDark() ? 'light' : 'dark');
      return;
    }

    const viewBtn = ev.target.closest('[data-list-mode]');
    if (viewBtn) {
      state.listMode = viewBtn.dataset.listMode === 'grid' ? 'grid' : 'rows';
      try { localStorage.setItem(LIST_MODE_KEY, state.listMode); } catch (_) { /* noop */ }
      renderToolbar();
      renderList();
      if (state.view !== 'list') location.hash = '/list';
      return;
    }

    const filterBtn = ev.target.closest('#btn-filters');
    if (filterBtn) {
      const panel = document.querySelector('#filter-panel');
      if (panel) panel.hidden = !panel.hidden;
      filterBtn.setAttribute('aria-expanded', String(panel ? !panel.hidden : false));
      return;
    }


    const datePick = ev.target.closest('[data-date-pick]');
    if (datePick) {
      const input = document.getElementById('xf-date');
      if (input) input.value = datePick.dataset.datePick;
      return;
    }

    const radiusChoice = ev.target.closest('[data-radius-choice]');
    if (radiusChoice) {
      state.radiusKm = Number(radiusChoice.dataset.radiusChoice);
      if (!state.filters.includes('near')) state.filters = [...state.filters, 'near'];
      applyFilters();
      closeSheet({ restoreHash: false });
      if (!state.userPos) locate({ silent: true });
      toast(`Радиус: ${radiusLabel(state.radiusKm)}`);
      return;
    }

    const preset = ev.target.closest('[data-xf-preset]');
    if (preset) {
      const [min, max] = preset.dataset.xfPreset.split(':');
      const minInput = document.getElementById('xf-price-min');
      const maxInput = document.getElementById('xf-price-max');
      if (minInput) minInput.value = min;
      if (maxInput) maxInput.value = max;
      return;
    }

    const applyBtn = ev.target.closest('[data-xf-apply]');
    if (applyBtn) {
      const kind = applyBtn.dataset.xfApply;
      if (kind === 'date') {
        const day = (document.getElementById('xf-date') || {}).value || null;
        state.dateFrom = day;
        state.dateTo = day;
      } else if (kind === 'venue') {
        state.venueIds = [...document.querySelectorAll('.xf-venue input:checked')].map((i) => i.value);
      } else if (kind === 'price') {
        const min = (document.getElementById('xf-price-min') || {}).value;
        const max = (document.getElementById('xf-price-max') || {}).value;
        const clamp = (v) => Math.max(0, Math.min(PRICE_CAP, Number(v)));
        state.priceMin = min === '' || min == null ? null : clamp(min);
        state.priceMax = max === '' || max == null ? null : clamp(max);
      }
      applyFilters();
      closeSheet({ restoreHash: false });
      return;
    }

    const clearBtn = ev.target.closest('[data-xf-clear]');
    if (clearBtn) {
      const kind = clearBtn.dataset.xfClear;
      if (kind === 'date') { state.dateFrom = null; state.dateTo = null; }
      if (kind === 'venue') { state.venueIds = []; }
      if (kind === 'price') { state.priceMin = null; state.priceMax = null; }
      applyFilters();
      closeSheet({ restoreHash: false });
      return;
    }

    if (ev.target.closest('[data-reset-filters]')) {
      state.filters = [];
      state.tag = null;
      state.query = '';
      state.dateFrom = null;
      state.dateTo = null;
      state.venueIds = [];
      state.priceMin = null;
      state.priceMax = null;
      if (el.searchInput) el.searchInput.value = '';
      applyFilters();
      const match = location.hash.match(/^#\/venue\/(.+)$/);
      if (match) {
        const venue = S.venueById(decodeURIComponent(match[1]));
        if (venue) openVenueSheet(venue);
      }
      return;
    }

    const goingBtn = ev.target.closest('[data-going]');
    if (goingBtn) {
      const on = toggleGoing(goingBtn.dataset.going);
      sendGoing(goingBtn.dataset.going, on ? 1 : -1);
      const label = goingBtn.querySelector('span');
      const value = goingBtn.querySelector('b');
      goingBtn.setAttribute('aria-pressed', String(on));
      goingBtn.setAttribute('aria-label', on ? 'Отменить «я иду»' : 'Отметить «я иду»');
      if (label) label.textContent = on ? 'Иду' : 'Я иду';
      if (value) value.textContent = on ? '✓ в кабинете' : 'Отметить →';
      toast(on ? 'Отмечено: я иду' : 'Отметка снята');
      return;
    }

    const profileTabBtn = ev.target.closest('[data-profile-tab]');
    if (profileTabBtn) {
      profileTab = profileTabBtn.dataset.profileTab;
      try { localStorage.setItem('afisha-profile-tab', profileTab); } catch (_) { /* noop */ }
      renderProfile();
      return;
    }

    const modeBtn = ev.target.closest('[data-profile-mode]');
    if (modeBtn) {
      profileMode = modeBtn.dataset.profileMode === 'past' ? 'past' : 'upcoming';
      try { localStorage.setItem('afisha-profile-mode', profileMode); } catch (_) { /* noop */ }
      renderProfile();
      return;
    }

    const profileAction = ev.target.closest('[data-profile-action]');
    if (profileAction) {
      const action = profileAction.dataset.profileAction;
      if (action === 'show-list') {
        location.hash = '/list';
        return;
      }
      if (action === 'suggest') {
        openSuggestSheet();
        return;
      }
      if (action === 'friends') {
        openFriendsSheet();
        return;
      }
      if (action === 'clear-history') {
        HISTORY = [];
        try { localStorage.setItem(HISTORY_KEY, '[]'); } catch (_) { /* noop */ }
        renderProfile();
        toast('История очищена');
        return;
      }
      if (action === 'show-today') {
        state.filters = ['today'];
        state.query = '';
        document.querySelectorAll('#filters .chip').forEach((chip) => chip.classList.toggle('is-on', chip.dataset.filter === 'today'));
        applyFilters();
        location.hash = '/list';
        return;
      }
      if (action === 'share' || action === 'invite') {
        const text = action === 'invite'
          ? 'Смотри афишу Кургана — концерты, спектакли, выставки: https://afisha-kurgan.ru/'
          : 'Афиша Кургана: https://afisha-kurgan.ru/';
        if (navigator.share) {
          navigator.share({ title: 'Афиша · Курган', text, url: 'https://afisha-kurgan.ru/' }).catch(() => {});
        } else if (navigator.clipboard) {
          navigator.clipboard.writeText(text).then(() => toast('Ссылка скопирована')).catch(() => toast(text));
        } else {
          toast(text);
        }
        return;
      }
      if (action === 'push-test') {
        if (!pushSupported() || Notification.permission !== 'granted') {
          toast('Сначала включите напоминания');
          return;
        }
        navigator.serviceWorker.ready
          .then((reg) => reg.showNotification('Афиша · Курган', { body: 'Проверка напоминаний — всё работает.', tag: 'afisha-test' }))
          .then(() => toast('Уведомление отправлено'))
          .catch(() => toast('Не удалось показать уведомление'));
        return;
      }
      if (action === 'ics') {
        const ics = allFavoritesICS();
        if (!ics) { toast('В избранном пока пусто'); return; }
        downloadBlob(ics, 'afisha-favorites.ics', 'text/calendar;charset=utf-8');
        toast('Календарь избранного скачан');
      } else if (action === 'ics-going') {
        const ics = allFavoritesICS([...GOING]);
        if (!ics) { toast('В «Я иду» пока пусто'); return; }
        downloadBlob(ics, 'afisha-going.ics', 'text/calendar;charset=utf-8');
        toast('Календарь «Я иду» скачан');
      } else if (action === 'share-list') {
        shareList();
      } else if (action === 'export') {
        exportProfile();
      } else if (action === 'import') {
        const input = document.getElementById('profile-import');
        if (input) input.click();
      } else if (action === 'clear') {
        appConfirm('Очистить данные?', 'Избранное, «я иду» и история будут удалены.').then((ok) => {
          if (!ok) return;
          FAVS = new Set();
          GOING = new Set();
          HISTORY = [];
          saveFavs();
          writeSet(GOING_KEY, GOING);
          try { localStorage.removeItem(HISTORY_KEY); } catch (_) { /* noop */ }
          renderCollections();
          renderProfile();
          toast('Данные очищены');
        });
      } else if (action === 'check-update') {
        checkForUpdate(true);
      } else if (action === 'force-update') {
        hardReload();
      } else if (action === 'push-on') {
        enablePush();
      } else if (action === 'push-off') {
        disablePush();
      } else if (action === 'sync-create') {
        syncSave().then((res) => {
          try { localStorage.setItem(SYNC_KEY, res.code); } catch (_) { /* noop */ }
          renderProfile();
          toast('Код синхронизации: ' + res.code);
        }).catch(() => toast('Не удалось создать код — проверьте интернет'));
      } else if (action === 'sync-push') {
        syncSave(syncCode()).then(() => toast('Сохранено на сервере'))
          .catch(() => toast('Не удалось сохранить'));
      } else if (action === 'sync-enter') {
        appPrompt('Код переноса', '', '8 символов').then((code) => {
          if (!code || !code.trim()) return;
          const clean = code.trim().toLowerCase();
          syncLoad(clean).then((data) => {
            mergeProfile(data);
            try { localStorage.setItem(SYNC_KEY, clean); } catch (_) { /* noop */ }
            renderCollections();
            renderProfile();
            toast('Данные объединены с другим устройством');
          }).catch((err) => toast('Не получилось: ' + err.message));
        });
      } else if (action === 'name') {
        appPrompt('Как вас зовут?', profileName()).then((name) => {
          if (name === null) return;
          setProfileName(name.trim());
          renderProfile();
        });
      }
      return;
    }

    const removeBtn = ev.target.closest('[data-profile-remove]');
    if (removeBtn) {
      const id = removeBtn.dataset.id;
      const kind = removeBtn.dataset.profileRemove;
      if (kind === 'fav') { FAVS.delete(id); saveFavs(); renderCollections(); }
      if (kind === 'going') { GOING.delete(id); writeSet(GOING_KEY, GOING); }
      if (kind === 'history') {
        HISTORY = HISTORY.filter((x) => x !== id);
        try { localStorage.setItem(HISTORY_KEY, JSON.stringify(HISTORY)); } catch (_) { /* noop */ }
      }
      renderProfile();
      return;
    }

    if (ev.target.closest('[data-build-route]')) { openRouteResult(); return; }
    if (ev.target.closest('[data-route-again]')) { openRouteWizard(); return; }

    const trackBtn = ev.target.closest('[data-track-click]');
    if (trackBtn) track('click', trackBtn.dataset.trackClick);

    const favBtn = ev.target.closest('[data-fav]');
    if (favBtn) {
      ev.stopPropagation();
      const on = toggleFav(favBtn.dataset.fav);
      favBtn.setAttribute('aria-pressed', String(on));
      favBtn.setAttribute('title', on ? 'В избранном' : 'В избранное');
      favBtn.setAttribute('aria-label', on ? 'Убрать из избранного' : 'Добавить в избранное');
      if (favBtn.classList.contains('hero__fav')) {
        favBtn.innerHTML = ICON.flag;
      } else if (!favBtn.classList.contains('pcard__fav')) {
        favBtn.innerHTML = on ? ICON.heartFilled : ICON.heart;
      }
      toast(on ? 'Добавлено в избранное' : 'Убрано из избранного');
      return;
    }

    const eventBtn = ev.target.closest('[data-event]');
    if (eventBtn) { openEventSheet(S.findEvent(eventBtn.dataset.event)); return; }

    const venueBtn = ev.target.closest('[data-venue]');
    if (venueBtn) { const v = S.venueById(venueBtn.dataset.venue); if (v) openVenueSheet(v); return; }

    const shareBtn = ev.target.closest('[data-share]');
    if (shareBtn) { shareEvent(shareBtn.dataset.share); return; }


    const icsBtn = ev.target.closest('[data-ics]');
    if (icsBtn) {
      const event = S.findEvent(icsBtn.dataset.ics);
      if (event) downloadICS(event);
    }
  });

  el.sheetClose.addEventListener('click', () => closeSheet());
  el.backdrop.addEventListener('click', (ev) => { if (ev.target === el.backdrop) closeSheet(); });
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') closeSheet(); });
  document.addEventListener('map:blank-click', () => {});

  el.btnGeo.addEventListener('click', () => locate());

  /* Закрытие шторки свайпом вниз */
  (function dragToClose() {
    let startY = null;
    el.sheetGrab.addEventListener('pointerdown', (ev) => {
      startY = ev.clientY;
      el.sheet.style.transition = 'none';
      try { el.sheetGrab.setPointerCapture(ev.pointerId); } catch (_) { /* noop */ }
    });
    el.sheetGrab.addEventListener('pointermove', (ev) => {
      if (startY == null) return;
      const dy = Math.max(0, ev.clientY - startY);
      el.sheet.style.transform = `translateY(${dy}px)`;
    });
    const end = (ev) => {
      if (startY == null) return;
      const dy = Math.max(0, ev.clientY - startY);
      el.sheet.style.transition = '';
      el.sheet.style.transform = '';
      startY = null;
      if (dy > 90) closeSheet();
    };
    el.sheetGrab.addEventListener('pointerup', end);
    el.sheetGrab.addEventListener('pointercancel', end);
  })();

  /* ── PWA, сеть, установка ────────────────────────────── */

  function updateNetwork() {
    el.offline.classList.toggle('is-visible', !navigator.onLine);
  }
  window.addEventListener('online', updateNetwork);
  window.addEventListener('offline', updateNetwork);
  updateNetwork();

  let installPrompt = null;
  window.addEventListener('beforeinstallprompt', (ev) => {
    ev.preventDefault();
    installPrompt = ev;
    el.btnInstall.hidden = false;
  });
  el.btnInstall.addEventListener('click', async () => {
    if (!installPrompt) return;
    installPrompt.prompt();
    const choice = await installPrompt.userChoice;
    if (choice.outcome === 'accepted') {
      el.btnInstall.hidden = true;
      toast('Приложение добавлено на главный экран');
    }
    installPrompt = null;
  });
  window.addEventListener('appinstalled', () => { el.btnInstall.hidden = true; });

  /* Автообновление: новая сборка на сервере подхватывается сама.
     Проверяем при запуске, при возврате в приложение и раз в 15 минут.
     Когда новый service worker встал — перезагружаемся один раз. */
  const UPDATE_INTERVAL = 15 * 60 * 1000;
  let reloading = false;

  async function hardReload() {
    try {
      const regs = await navigator.serviceWorker.getRegistrations();
      await Promise.all(regs.map((r) => r.unregister()));
      const keys = await caches.keys();
      await Promise.all(keys.map((k) => caches.delete(k)));
    } catch (_) { /* не критично */ }
    const clean = location.pathname + '?v=' + Date.now() + location.hash;
    location.replace(clean);
  }

  async function checkForUpdate(force) {
    if (!navigator.onLine) { toast('Нет сети — проверю позже'); return; }
    try {
      const res = await fetch('index.html?ts=' + Date.now(), { cache: 'no-store' });
      const text = await res.text();
      const match = text.match(/name="afisha-build" content="([^"]+)"/);
      const fresh = match ? match[1] : '';
      const differs = fresh && APP_BUILD && fresh !== APP_BUILD;

      if (differs) {
        toast('Есть новая версия — обновляю');
        await hardReload();
        return;
      }

      const reg = await navigator.serviceWorker.getRegistration();
      if (reg) reg.update().catch(() => { /* сеть пропала */ });

      if (force) toast('У вас последняя версия: ' + (APP_BUILD || '—'));
    } catch (_) {
      if (force) toast('Не удалось проверить обновление');
    }
  }

  function setupAutoUpdate() {
    if (!('serviceWorker' in navigator) || !location.protocol.startsWith('http')) return;

    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (reloading) return;
      reloading = true;
      try { sessionStorage.setItem('afisha-updated', '1'); } catch (_) { /* приватный режим */ }
      location.reload();
    });

    // после перезагрузки показываем короткое подтверждение
    try {
      if (sessionStorage.getItem('afisha-updated') === '1') {
        sessionStorage.removeItem('afisha-updated');
        setTimeout(() => toast('Приложение обновлено'), 900);
      }
    } catch (_) { /* приватный режим */ }

    const check = (reg) => {
      if (!reg || !navigator.onLine) return;
      reg.update().catch(() => { /* нет сети — проверим позже */ });
    };

    navigator.serviceWorker.register('sw.js', { updateViaCache: 'none' })
      .then((reg) => {
        check(reg);
        setInterval(() => check(reg), UPDATE_INTERVAL);

        reg.addEventListener('updatefound', () => {
          const fresh = reg.installing;
          if (!fresh) return;
          fresh.addEventListener('statechange', () => {
            if (fresh.state === 'installed' && navigator.serviceWorker.controller) {
              // новый воркер встал и сам вызывает skipWaiting — остаётся перезагрузиться
              if (!reloading) {
                reloading = true;
                try { sessionStorage.setItem('afisha-updated', '1'); } catch (_) { /* noop */ }
                location.reload();
              }
            }
          });
        });

        document.addEventListener('visibilitychange', () => {
          if (!document.hidden) check(reg);
        });
        window.addEventListener('online', () => check(reg));
      })
      .catch(() => { /* офлайн-режим просто не включится */ });
  }

  /* ── Погода в Кургане ─────────────────────────────────── */

  const WEATHER_KEY = 'afisha-weather';
  const WEATHER_TTL = 30 * 60 * 1000;
  const WEATHER_CODES = {
    0: ['ясно', 'clear'], 1: ['преимущественно ясно', 'clear'], 2: ['переменная облачность', 'partly'], 3: ['пасмурно', 'cloud'],
    45: ['туман', 'fog'], 48: ['изморозь', 'fog'],
    51: ['морось', 'rain'], 53: ['морось', 'rain'], 55: ['морось', 'rain'], 56: ['ледяная морось', 'rain'], 57: ['ледяная морось', 'rain'],
    61: ['дождь', 'rain'], 63: ['дождь', 'rain'], 65: ['сильный дождь', 'rain'], 66: ['ледяной дождь', 'rain'], 67: ['ледяной дождь', 'rain'],
    71: ['снег', 'snow'], 73: ['снег', 'snow'], 75: ['сильный снег', 'snow'], 77: ['снежная крупа', 'snow'],
    80: ['ливень', 'rain'], 81: ['ливень', 'rain'], 82: ['сильный ливень', 'rain'], 85: ['снегопад', 'snow'], 86: ['снегопад', 'snow'],
    95: ['гроза', 'thunder'], 96: ['гроза с градом', 'thunder'], 99: ['гроза с градом', 'thunder'],
  };

  function weatherKind(code, isDay) {
    const meta = WEATHER_CODES[code] || ['облачно', 'cloud'];
    let kind = meta[1];
    if (!isDay) {
      if (kind === 'clear') kind = 'clear-night';
      else if (kind === 'partly') kind = 'partly-night';
    }
    return { text: meta[0], kind };
  }

  function weatherIcon(kind, cls = '') {
    const sun = '<circle class="wi-sun" cx="12" cy="12" r="4.1"></circle><g class="wi-rays" stroke-linecap="round"><path d="M12 2.6v2.1M12 19.3v2.1M2.6 12h2.1M19.3 12h2.1M5.3 5.3l1.5 1.5M17.2 17.2l1.5 1.5M18.7 5.3l-1.5 1.5M6.8 17.2l-1.5 1.5"></path></g>';
    const moon = '<path class="wi-moon" d="M20 14.6A8 8 0 0 1 9.4 4a8 8 0 1 0 10.6 10.6Z"></path>';
    const cloud = '<path class="wi-cloud" d="M6.8 18.5h9.6a4 4 0 0 0 .5-8 5.6 5.6 0 0 0-10.8 1.5 3.6 3.6 0 0 0 .7 6.5Z"></path>';
    const cloudSmall = '<path class="wi-cloud" d="M11 17.5h6.4a2.9 2.9 0 0 0 .3-5.8 4.1 4.1 0 0 0-7.9 1.1 2.6 2.6 0 0 0 1.2 4.7Z"></path>';
    const drops = '<g class="wi-drops" stroke-linecap="round"><path d="M8.4 20.1l-.9 2M12 20.1l-.9 2M15.6 20.1l-.9 2"></path></g>';
    const flakes = '<g class="wi-drops"><circle cx="8.6" cy="21.4" r="1"></circle><circle cx="12.4" cy="21.9" r="1"></circle><circle cx="16" cy="21.4" r="1"></circle></g>';
    const bolt = '<path class="wi-bolt" d="M12.6 19.2h3l-2.1 3.6 1.6-5.1h-2.3Z"></path>';
    const fog = '<g class="wi-drops" stroke-linecap="round"><path d="M7 20.4h10M8.5 22.6h7"></path></g>';

    let body = '';
    if (kind === 'clear') body = sun;
    else if (kind === 'clear-night') body = moon;
    else if (kind === 'partly') body = `<g transform="translate(4.6 2.2) scale(.62)">${sun}</g><g transform="translate(3.2 5.2) scale(.82)">${cloudSmall}</g>`;
    else if (kind === 'partly-night') body = `<g transform="translate(4.2 2.4) scale(.6)">${moon}</g><g transform="translate(3.2 5.6) scale(.8)">${cloudSmall}</g>`;
    else if (kind === 'cloud') body = cloud;
    else if (kind === 'fog') body = cloud + fog;
    else if (kind === 'rain') body = cloud + drops;
    else if (kind === 'snow') body = cloud + flakes;
    else if (kind === 'thunder') body = cloud + bolt;
    else body = cloud;

    return `<svg class="wi ${cls}" viewBox="0 0 24 26" fill="none" stroke-width="1.6" aria-hidden="true">${body}</svg>`;
  }

  function renderWeatherBand(kind, night) {
    const band = document.querySelector('#weather-band');
    if (!band) return;
    band.hidden = false;
    band.className = `weather-band wb--${kind}${night ? ' is-night' : ''}`;

    const cloud = (x, y, s, o) => `<g class="wb-cloud" transform="translate(${x} ${y}) scale(${s})" opacity="${o}">
      <ellipse cx="74" cy="54" rx="48" ry="30" fill="url(#wb-cg)"></ellipse>
      <ellipse cx="118" cy="48" rx="40" ry="27" fill="url(#wb-cg)"></ellipse>
      <ellipse cx="36" cy="62" rx="30" ry="20" fill="url(#wb-cg)"></ellipse>
      <ellipse cx="86" cy="72" rx="60" ry="22" fill="url(#wb-cg)"></ellipse>
      <ellipse cx="62" cy="44" rx="28" ry="16" fill="#ffffff" opacity=".5"></ellipse>
    </g>`;

    let clouds = '';
    if (kind === 'clear') clouds = cloud(246, 6, 0.52, 0.4);
    else if (kind === 'partly') clouds = cloud(-26, 2, 0.82, 1) + cloud(240, -6, 0.64, 0.7) + cloud(70, 206, 0.5, 0.35);
    else if (kind === 'cloud') clouds = cloud(-50, 0, 1, 1) + cloud(128, -20, 0.8, 1) + cloud(256, 8, 0.84, 0.95) + cloud(-10, 196, 0.66, 0.5) + cloud(236, 206, 0.58, 0.42);
    else if (kind === 'rain') clouds = cloud(-50, 0, 1.04, 1) + cloud(126, -22, 0.82, 1) + cloud(252, 10, 0.86, 0.96) + cloud(-14, 188, 0.7, 0.55) + cloud(232, 202, 0.6, 0.45);
    else if (kind === 'snow') clouds = cloud(-46, 2, 1, 1) + cloud(142, -18, 0.82, 1) + cloud(258, 10, 0.82, 0.95) + cloud(-10, 194, 0.68, 0.5) + cloud(234, 204, 0.58, 0.42);
    else if (kind === 'fog') clouds = cloud(-32, 10, 0.94, 0.6) + cloud(184, 0, 0.72, 0.45);
    else if (kind === 'thunder') clouds = cloud(-50, -4, 1.06, 1) + cloud(122, -26, 0.9, 1) + cloud(248, 6, 0.92, 1) + cloud(-16, 190, 0.74, 0.6) + cloud(230, 200, 0.64, 0.5);
    else clouds = cloud(-30, -30, 0.9, 0.9);

    const drop = (i) => {
      const x = 10 + ((i * 61) % 366);
      const y = 96 + ((i * 43) % 140);
      const delay = ((i % 9) * 0.13).toFixed(2);
      const dur = (1.05 + (i % 5) * 0.09).toFixed(2);
      const sc = (0.7 + (i % 4) * 0.14).toFixed(2);
      return `<g transform="translate(${x} ${y}) scale(${sc})"><path class="wb-drop" style="--d:${delay}s;--t:${dur}s" d="M0 0C5 9 8 14 8 19a8 8 0 0 1-16 0C-8 14-5 9 0 0Z"></path></g>`;
    };

    const flake = (i) => {
      const x = 8 + ((i * 71) % 372);
      const y = 70 + ((i * 37) % 160);
      const delay = ((i % 11) * 0.55).toFixed(2);
      const dur = (6 + (i % 5) * 1.1).toFixed(1);
      const sc = (0.7 + (i % 4) * 0.2).toFixed(2);
      return `<g transform="translate(${x} ${y}) scale(${sc})"><path class="wb-flake" style="--d:${delay}s;--t:${dur}s" d="M0-7V7M-6-3.5L6 3.5M-6 3.5L6-3.5M-2.4-5.2L0-3.6l2.4-1.6M-2.4 5.2L0 3.6l2.4 1.6"></path></g>`;
    };

    let precip = '';
    if (kind === 'rain') precip = Array.from({ length: 34 }, (_, i) => drop(i)).join('');
    else if (kind === 'thunder') precip = Array.from({ length: 20 }, (_, i) => drop(i)).join('');
    else if (kind === 'snow') precip = Array.from({ length: 28 }, (_, i) => flake(i)).join('');

    const sun = (kind === 'clear' || kind === 'partly')
      ? `<circle class="wb-sun" cx="318" cy="16" r="30"></circle>`
      : '';
    const bolt = kind === 'thunder'
      ? `<g class="wb-bolt" transform="translate(168 118)"><path d="M0 0h30L16 40h18L-8 108l12-52H-12Z"></path></g>`
      : '';

    band.innerHTML = `
      <div class="wb-sky"></div>
      <div class="wb-glow"></div>
      <svg class="wb-art" viewBox="0 0 390 330" preserveAspectRatio="xMidYMin slice" aria-hidden="true">
        <defs>
          <linearGradient id="wb-cg" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stop-color="var(--cg-top, #ffffff)"></stop>
            <stop offset=".55" stop-color="var(--cg-mid, #f3f8ff)"></stop>
            <stop offset="1" stop-color="var(--cg-bot, #c4d9f0)"></stop>
          </linearGradient>
        </defs>
        <g class="wb-clouds">${clouds}</g>
        <g class="wb-precip-art">${precip}</g>
        ${bolt}
        <rect class="wb-flash" width="390" height="260"></rect>
      </svg>
      <div class="wb-precip"></div>`;
  }

  function renderWeather() {
    let w = null;
    try { w = JSON.parse(localStorage.getItem(WEATHER_KEY) || 'null'); } catch (_) { /* noop */ }
    if (!w || !Number.isFinite(w.t)) return;

    const meta = weatherKind(w.code, w.day !== false);
    const chip = document.querySelector('#weather-chip');
    const icon = document.querySelector('#weather-icon');
    const temp = document.querySelector('#weather-temp');
    const desc = document.querySelector('#weather-desc');
    if (!chip || !icon) return;
    const t = Math.round(w.t);
    icon.innerHTML = weatherIcon(meta.kind);
    temp.textContent = `${t > 0 ? '+' : ''}${t}°`;
    desc.textContent = meta.text;
    chip.hidden = false;
    const sky = document.querySelector('#weather-sky');
    if (sky) sky.innerHTML = weatherIcon(meta.kind, 'weather-sky__icon');
    renderWeatherBand(meta.kind, document.documentElement.classList.contains('theme-dark'));
  }

  async function loadWeather() {
    let cached = null;
    try { cached = JSON.parse(localStorage.getItem(WEATHER_KEY) || 'null'); } catch (_) { /* noop */ }
    if (cached && Number.isFinite(cached.t) && Date.now() - cached.at < WEATHER_TTL) {
      renderWeather();
      return;
    }
    try {
      const res = await fetch('https://api.open-meteo.com/v1/forecast?latitude=55.4408&longitude=65.3411&current=temperature_2m,weather_code,is_day&timezone=Asia%2FYekaterinburg', { cache: 'no-store' });
      const data = await res.json();
      const cur = data && data.current;
      if (!cur || !Number.isFinite(cur.temperature_2m)) return;
      const payload = { t: cur.temperature_2m, code: cur.weather_code, day: cur.is_day === 1, at: Date.now() };
      try { localStorage.setItem(WEATHER_KEY, JSON.stringify(payload)); } catch (_) { /* noop */ }
      renderWeather();
    } catch (_) {
      if (cached && Number.isFinite(cached.t)) renderWeather();
    }
  }

  /* ── Светлая и тёмная тема ───────────────────────────── */

  const THEME_KEY = 'afisha-theme';

  function effectiveDark() {
    const root = document.documentElement;
    if (root.classList.contains('theme-dark')) return true;
    if (root.classList.contains('theme-light')) return false;
    return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  }

  function paintThemeButton() {
    const dark = effectiveDark();
    const btn = document.querySelector('#btn-theme');
    if (!btn) return;
    btn.classList.toggle('is-dark', dark);
    btn.setAttribute('aria-label', dark ? 'Включить светлую тему' : 'Включить тёмную тему');
    btn.setAttribute('title', dark ? 'Светлая тема' : 'Тёмная тема');
  }

  function setTheme(mode) {
    const root = document.documentElement;
    root.classList.toggle('theme-dark', mode === 'dark');
    root.classList.toggle('theme-light', mode === 'light');
    try { localStorage.setItem(THEME_KEY, mode); } catch (_) { /* noop */ }
    paintThemeButton();
    renderWeather();
    document.dispatchEvent(new CustomEvent('afisha:theme'));
  }

  /* ── Старт ───────────────────────────────────────────── */

  function start() {
    const p = S.parts(state.now.toISOString());
    el.brandSub.textContent = `${p.d} ${S.MONTHS[p.m - 1]} · ${S.WEEKDAYS_FULL[p.wd]}`;
    let savedTheme = '';
    try { savedTheme = localStorage.getItem(THEME_KEY) || ''; } catch (_) { /* noop */ }
    if (savedTheme === 'dark' || savedTheme === 'light') setTheme(savedTheme);
    paintThemeButton();

    loadWeather();
    renderChips();
    renderMenu();
    renderPlaces();
    renderCollections();
    renderList();
    renderCalendar();
    initMap();
    applyRoute();
    setupAutoUpdate();
    loadFriends();
    const friendParam = new URLSearchParams(location.search).get('friend');
    if (friendParam) {
      addFriend(friendParam).finally(() => {
        try { history.replaceState(null, '', location.pathname + location.hash); } catch (_) { /* noop */ }
      });
    }

    setInterval(() => { state.now = new Date(); renderChips(); }, 60_000);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) { state.now = new Date(); renderChips(); renderList(); renderCalendar(); refreshMap(); checkForUpdate(false); }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
