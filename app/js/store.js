/* Слой данных и чистая логика афиши: фильтры, даты, цены, расстояния.
   Без DOM — можно гонять в Node (см. tools/test_store.mjs). */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.AfishaStore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const DATA = (typeof window !== 'undefined' && window.AFISHA_DATA) || { venues: [], events: [], meta: {} };
  const TZ = 'Asia/Yekaterinburg';
  const EVENING_HOURS = 4; // событие считаем прошедшим через 4 часа после начала

  const VENUES = DATA.venues || [];
  const VENUE_BY_ID = new Map(VENUES.map((v) => [v.id, v]));
  const ALL_EVENTS = (DATA.events || []).slice().sort((a, b) => a.date_start.localeCompare(b.date_start));

  const WEEKDAYS = ['вс', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'];
  const WEEKDAYS_FULL = ['воскресенье', 'понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота'];
  const MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
  const MONTHS_NOM = ['январь', 'февраль', 'март', 'апрель', 'май', 'июнь', 'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь'];

  const partsFmt = new Intl.DateTimeFormat('en-CA', {
    timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hour12: false,
  });

  /** Разбор ISO-даты в «городские» части, независимо от часового пояса устройства. */
  function parts(iso) {
    const d = new Date(iso);
    const p = {};
    for (const { type, value } of partsFmt.formatToParts(d)) p[type] = value;
    // «24:00» в некоторых движках — приводим к 00:00
    const hour = p.hour === '24' ? '00' : p.hour;
    // гражданская дата в UTC-полночь: так день недели не зависит от пояса устройства
    const civil = new Date(Date.UTC(+p.year, +p.month - 1, +p.day));
    return {
      civil, y: +p.year, m: +p.month, d: +p.day, hh: +hour, mm: +p.minute,
      wd: civil.getUTCDay(),
      key: `${p.year}-${p.month}-${p.day}`,
    };
  }

  function dateKey(iso) { return parts(iso).key; }

  function nowParts(now) {
    return parts((now || new Date()).toISOString());
  }

  function isPast(iso, now) {
    const start = new Date(iso).getTime();
    return start + EVENING_HOURS * 3600e3 < (now || new Date()).getTime();
  }

  function isToday(iso, now) { return dateKey(iso) === nowParts(now).key; }

  function isTomorrow(iso, now) {
    const n = nowParts(now);
    const tomorrow = new Date(n.civil.getTime() + 86400e3).toISOString().slice(0, 10);
    return dateKey(iso) === tomorrow;
  }

  function weekdayIndex(iso) { return parts(iso).wd; }

  /** Ближайшие выходные: сегодняшняя суббота/воскресенье или следующие. */
  function weekendKeys(now) {
    const n = nowParts(now);
    // выходные включают сегодня, если сегодня суббота или воскресенье
    const toSat = n.wd === 6 ? 0 : n.wd === 0 ? -1 : 6 - n.wd;
    const sat = n.civil.getTime() + toSat * 86400e3;
    const sun = sat + 86400e3;
    const fmt = (ts) => new Date(ts).toISOString().slice(0, 10);
    return new Set([fmt(sat), fmt(sun)]);
  }

  function isWeekendUpcoming(iso, now) { return weekendKeys(now).has(dateKey(iso)); }

  function plural(n, one, few, many) {
    const a = Math.abs(n) % 100, b = a % 10;
    if (a > 10 && a < 20) return many;
    if (b > 1 && b < 5) return few;
    if (b === 1) return one;
    return many;
  }

  function dayLabel(iso, now) {
    if (isToday(iso, now)) return 'Сегодня';
    if (isTomorrow(iso, now)) return 'Завтра';
    const p = parts(iso);
    const wd = WEEKDAYS_FULL[p.wd];
    return wd.charAt(0).toUpperCase() + wd.slice(1);
  }

  function fmtDay(iso) {
    const p = parts(iso);
    return `${p.d} ${MONTHS[p.m - 1]}`;
  }

  function fmtTime(iso) {
    const p = parts(iso);
    return `${String(p.hh).padStart(2, '0')}:${String(p.mm).padStart(2, '0')}`;
  }

  function fmtLongDate(iso) {
    const p = parts(iso);
    const wd = WEEKDAYS[p.wd];
    return `${wd}, ${p.d} ${MONTHS[p.m - 1]} · ${fmtTime(iso)}`;
  }

  // «в часы работы», «весь день» вместо точного времени
  function eventTime(e) {
    if (e && e.time_note) {
      if (e.time_note === 'в часы работы') {
        const venue = eventVenue(e);
        if (venue && venue.hours_short) return `в часы работы, ${venue.hours_short}`;
      }
      return e.time_note;
    }
    return e ? fmtTime(e.date_start) : '';
  }

  function eventRange(e) {
    if (!e || !e.date_end || isOvernight(e)) return '';
    if ((e.date_end || '').slice(0, 10) === (e.date_start || '').slice(0, 10)) return '';
    return `${fmtDayShort(e.date_start)}–${fmtDayShort(e.date_end)}`;
  }

  function periodLabel(e, now = new Date()) {
    if (!e || !e.date_end || isOvernight(e)) return '';
    const lastDay = (e.date_end || '').slice(0, 10);
    const firstDay = (e.date_start || '').slice(0, 10);
    if (!lastDay || lastDay === firstDay) return '';
    return `${fmtDayShort(e.date_start)}–${fmtDayShort(e.date_end)}`;
  }

  function fmtLongDateRange(e) {
    const p = parts(e.date_start);
    const wd = WEEKDAYS[p.wd];
    const base = `${wd}, ${p.d} ${MONTHS[p.m - 1]}`;
    const ends = e.date_end && !isOvernight(e) && (e.date_end || '').slice(0, 10) !== (e.date_start || '').slice(0, 10);
    return `${base}${ends ? ' – ' + fmtDay(e.date_end) : ''} · ${eventTime(e)}`;
  }

  function fmtDayShort(iso) {
    const p = parts(iso);
    return `${p.d}.${String(p.m).padStart(2, '0')}`;
  }

  function money(n) {
    return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ') + ' ₽';
  }

  function priceLabel(e) {
    if (e.is_free) return 'Бесплатно';
    const min = e.price_min, max = e.price_max;
    if (min == null && max == null) return 'Цена на сайте';
    // «от» — только когда цены действительно разные; одна цена так и пишется
    if (min != null && max != null && max !== min) return `от ${money(min)}`;
    return money(min != null ? min : max);
  }

  function priceRange(e) {
    if (e.is_free) return 'Вход свободный';
    const min = e.price_min, max = e.price_max;
    if (min == null && max == null) return 'уточняйте';
    if (min != null && max != null && min !== max) return `${money(min)} – ${money(max)}`;
    return money(min != null ? min : max);
  }

  function distanceKm(a, b) {
    if (!a || !b) return null;
    const R = 6371, rad = Math.PI / 180;
    const dLat = (b.lat - a.lat) * rad, dLng = (b.lng - a.lng) * rad;
    const s = Math.sin(dLat / 2) ** 2 +
      Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(s));
  }

  function fmtDistance(km) {
    if (km == null) return '';
    if (km < 1) return `${Math.round(km * 1000 / 50) * 50} м`;
    return `${km.toFixed(1).replace('.', ',')} км`;
  }

  const NEAR_RADIUS_KM = 5;

  const FILTERS = [
    { id: 'all', label: 'Все', icon: '' },
    { id: 'today', label: 'Сегодня', icon: '' },
    { id: 'weekend', label: 'Выходные', icon: '' },
    { id: 'free', label: 'Бесплатно', icon: '' },
    { id: 'near', label: 'Рядом', icon: '' },
  ];

  function eventVenue(e) { return VENUE_BY_ID.get(e.venue_id) || null; }

  function venueName(e) {
    const v = eventVenue(e);
    return v ? v.short_name || v.name : '';
  }

  function matchesQuery(e, q) {
    if (!q) return true;
    const needle = q.trim().toLowerCase();
    if (!needle) return true;
    const v = eventVenue(e);
    const hay = [
      e.title, e.genre, e.hall, v && v.short_name, v && v.name, v && v.address,
      (e.tags || []).join(' '),
    ].filter(Boolean).join(' ').toLowerCase();
    return needle.split(/\s+/).every((w) => hay.includes(w));
  }

  function matchesOne(e, filter, now, userPos, radiusKm) {
    switch (filter) {
      case 'today': return displayDay(e, now) === nowParts(now).key;
      case 'weekend': return occurrenceDays(e).some((day) => weekendKeys(now).has(day));
      case 'free': return !!e.is_free;
      case 'near': {
        // без геолокации «рядом» ничего не отсекает: показываем всё
        if (!userPos) return true;
        const v = eventVenue(e);
        return !!v && distanceKm(userPos, v) <= (radiusKm || NEAR_RADIUS_KM);
      }
      default: return true;
    }
  }

  /** Фильтры складываются: событие должно подходить под каждый выбранный. */
  function matchesFilters(e, filters, now, userPos, radiusKm) {
    if (!filters || !filters.length) return true;
    return filters.every((f) => matchesOne(e, f, now, userPos, radiusKm));
  }

  // старое имя для совместимости с тестами
  const matchesFilter = (e, filter, now, userPos, radiusKm) => matchesOne(e, filter, now, userPos, radiusKm);

  function selectEvents({ filters = [], filter = 'all', query = '', now = new Date(),
                          userPos = null, radiusKm = null, includePast = false,
                          dateFrom = null, dateTo = null, venueIds = null,
                          priceMin = null, priceMax = null } = {}) {
    // обратная совместимость: старый одиночный filter
    const active = Array.isArray(filters) && filters.length
      ? filters
      : (filter && filter !== 'all' ? [filter] : []);

    const venues = venueIds && venueIds.length ? new Set(venueIds) : null;

    return ALL_EVENTS.filter((e) => {
      if (!includePast && isPast(e.date_start, now)) {
        // выставка идёт до date_end — она ещё актуальна
        const lastDay = (e.date_end || '').slice(0, 10);
        if (!lastDay || lastDay < nowParts(now).key) return false;
      }
      if (!matchesQuery(e, query)) return false;
      if (!matchesFilters(e, active, now, userPos, radiusKm)) return false;

      // диапазон дат (включительно, по календарным дням):
      // событие попадает в день, если оно идёт в этот день, а не только начинается в него
      const startDay = (e.date_start || '').slice(0, 10);
      let endDay = (e.date_end || e.date_start || '').slice(0, 10);
      if (isOvernight(e)) endDay = startDay;
      if (dateFrom && endDay < dateFrom) return false;
      if (dateTo && startDay > dateTo) return false;

      // выбранные площадки
      if (venues && !venues.has(e.venue_id)) return false;

      // цена: событие подходит, если его нижняя цена в пределах диапазона
      if (priceMin != null || priceMax != null) {
        if (e.is_free) {
          if (priceMin != null && priceMin > 0) return false;
        } else if (e.price_min == null) {
          return false;
        } else {
          if (priceMin != null && e.price_min < priceMin) return false;
          if (priceMax != null && e.price_min > priceMax) return false;
        }
      }
      return true;
    });
  }

  function maxPrice() {
    let top = 0;
    for (const e of ALL_EVENTS) {
      const value = e.price_max != null ? e.price_max : e.price_min;
      if (value != null && value > top) top = value;
    }
    return top;
  }

  function sortEvents(list, mode, userPos) {
    const out = list.slice();
    const clock = (e) => (e.date_start || '').slice(11, 16);
    if (mode === 'price') {
      out.sort((a, b) => (a.is_free ? 0 : a.price_min ?? 1e9) - (b.is_free ? 0 : b.price_min ?? 1e9)
        || a.date_start.localeCompare(b.date_start));
    } else if (mode === 'venue') {
      out.sort((a, b) => {
        const va = eventVenue(a), vb = eventVenue(b);
        const na = va ? va.name : '', nb = vb ? vb.name : '';
        return na.localeCompare(nb, 'ru') || a.date_start.localeCompare(b.date_start);
      });
    } else if (mode === 'time') {
      // время всегда живёт внутри дня: сначала дата, потом часы
      out.sort((a, b) => a.date_start.slice(0, 10).localeCompare(b.date_start.slice(0, 10))
        || clock(a).localeCompare(clock(b)));
    } else if (mode === 'near' && userPos) {
      out.sort((a, b) => {
        const da = distanceKm(userPos, eventVenue(a)) ?? 1e9;
        const db = distanceKm(userPos, eventVenue(b)) ?? 1e9;
        return da - db;
      });
    } else {
      out.sort((a, b) => a.date_start.localeCompare(b.date_start));
    }
    return out;
  }

  function isOvernight(e) {
    if (!e || !e.date_end) return false;
    const start = e.date_start || '';
    const end = e.date_end || '';
    const startDay = start.slice(0, 10);
    const endDay = end.slice(0, 10);
    if (!startDay || !endDay || startDay === endDay) return false;
    const diff = Math.round((new Date(`${endDay}T00:00:00+05:00`) - new Date(`${startDay}T00:00:00+05:00`)) / 86400000);
    const startHour = Number(start.slice(11, 13));
    const endHour = Number(end.slice(11, 13));
    return diff === 1 && startHour >= 18 && endHour <= 12;
  }

  function displayDay(e, now) {
    const start = (e.date_start || '').slice(0, 10);
    const end = (e.date_end || '').slice(0, 10);
    if (isOvernight(e)) return start;
    const today = nowParts(now || new Date()).key;
    if (end && start < today && today <= end) return today;
    return start;
  }

  function occurrenceDays(e, limit = 62) {
    const start = (e.date_start || '').slice(0, 10);
    const end = (e.date_end || '').slice(0, 10);
    if (isOvernight(e)) return [start];
    if (!end || end === start) return [start];
    const days = [];
    const cursor = new Date(`${start}T00:00:00`);
    const last = new Date(`${end}T00:00:00`);
    let guard = 0;
    while (cursor <= last && guard < limit) {
      const key = `${cursor.getFullYear()}-${String(cursor.getMonth() + 1).padStart(2, '0')}-${String(cursor.getDate()).padStart(2, '0')}`;
      days.push(key);
      cursor.setDate(cursor.getDate() + 1);
      guard += 1;
    }
    return days.length ? days : [start];
  }

  function groupByDay(list, now, options = {}) {
    const groups = [];
    const index = new Map();
    const today = nowParts(now || new Date()).key;
    const from = options.from || '';
    const to = options.to || '';
    const add = (key, e) => {
      if (!index.has(key)) {
        const iso = `${key}T12:00:00+05:00`;
        const g = { key, label: dayLabel(iso, now), date: fmtDay(iso), items: [] };
        index.set(key, g);
        groups.push(g);
      }
      index.get(key).items.push(e);
    };
    for (const e of list) {
      if (options.expandPeriods) {
        // Длительное событие показываем в каждом дне, когда оно идёт.
        const days = occurrenceDays(e).filter((day) => day >= today
          && (!from || day >= from) && (!to || day <= to));
        for (const day of days) add(day, e);
        continue;
      }
      let key = displayDay(e, now);
      // Если выбран один конкретный день, показываем событие именно в этом дне.
      if (from && to && from === to && occurrenceDays(e).includes(from)) key = from;
      add(key, e);
    }
    groups.sort((a, b) => String(a.key).localeCompare(String(b.key)));
    return groups;
  }

  function filterCounts(now, userPos) {
    const counts = {};
    for (const f of FILTERS) {
      counts[f.id] = selectEvents({ filter: f.id, now, userPos }).length;
    }
    return counts;
  }

  function venueEvents(venueId, now) {
    const today = nowParts(now || new Date()).key;
    return ALL_EVENTS.filter((e) => {
      if (e.venue_id !== venueId) return false;
      // Выставка/фестиваль идёт до date_end — она ещё актуальна, даже если началась раньше.
      const endDay = (e.date_end || e.date_start || '').slice(0, 10);
      return endDay >= today;
    });
  }

  function venueCounts(now) {
    const counts = new Map();
    const today = nowParts(now || new Date()).key;
    for (const e of ALL_EVENTS) {
      const endDay = (e.date_end || e.date_start || '').slice(0, 10);
      if (endDay < today) continue;
      counts.set(e.venue_id, (counts.get(e.venue_id) || 0) + 1);
    }
    return counts;
  }

  function heroEvent(venueId, now) {
    return venueEvents(venueId, now)[0] || null;
  }

  function meta() { return DATA.meta || {}; }

  function findEvent(id) { return ALL_EVENTS.find((e) => e.id === id) || null; }

  return {
    TZ, FILTERS, NEAR_RADIUS_KM,
    venues: VENUES, events: ALL_EVENTS, meta, findEvent, venueById: (id) => VENUE_BY_ID.get(id) || null,
    parts, dateKey, isPast, isToday, isTomorrow, isWeekendUpcoming, weekendKeys,
    dayLabel, fmtDay, fmtDayShort, fmtTime, fmtLongDate, eventTime, eventRange, periodLabel, displayDay, occurrenceDays, fmtLongDateRange, plural, money, priceLabel, priceRange,
    distanceKm, fmtDistance, maxPrice, selectEvents, sortEvents, groupByDay, filterCounts, matchesFilters,
    matchesQuery, matchesFilter, venueEvents, venueCounts, heroEvent, eventVenue, venueName,
    WEEKDAYS, WEEKDAYS_FULL, MONTHS, MONTHS_NOM,
  };
});
