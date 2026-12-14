/* Карта площадок на Leaflet + OpenStreetMap.
   На обзорном масштабе близкие площадки собираются в кластер с суммой событий.
   Маркеры не удаляются с карты (иначе Leaflet рвёт ссылки на иконки) — скрываются. */
(function (root) {
  'use strict';

  // Бесплатные тёмные тайлы (CARTO) требуют API-ключ, поэтому для тёмной темы
  // берём те же OSM-тайлы и инвертируем их CSS-фильтром (см. app.css).
  const TILE_LIGHT = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png';
  const TILE_DARK = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png';
  const ATTRIBUTION =
    '© OpenStreetMap contributors';
  const CLUSTER_PX = 64;        // объединяем маркеры, чтобы подписи не налезали
  const CLUSTER_OFF_ZOOM = 14.0; // с этого масштаба показываем всё по отдельности

  let map = null;
  let tileLayer = null;
  let clusterLayer = null;
  let eventLayer = null;
  let eventPins = [];
  let mode = 'venues';
  let onEvent = () => {};
  let markers = new Map();
  let countsCache = new Map();
  let userMarker = null;
  let onVenue = null;
  let compact = false;
  let pending = false;

  const prefersDark = () => {
    const root = document.documentElement;
    if (root.classList.contains('theme-dark')) return true;
    if (root.classList.contains('theme-light')) return false;
    return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  };

  function labelOf(venue) {
    return venue.map_label || venue.short_name || venue.name;
  }

  function pinHTML(venue, count) {
    const empty = count === 0;
    const badge = empty ? '·' : String(count);
    return `<div class="pin ${empty ? 'pin--empty' : ''}" style="--pin-accent:${venue.accent || '#3f4bc8'}">
      <span class="pin__dot">${badge}</span>
      <span class="pin__name">${escapeHTML(labelOf(venue))}</span>
    </div>`;
  }

  function clusterHTML(total) {
    if (!total) return `<div class="pin pin--cluster pin--cluster--empty"><span class="pin__dot">·</span></div>`;
    return `<div class="pin pin--cluster"><span class="pin__dot">${total}</span></div>`;
  }

  function escapeHTML(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function setTiles() {
    if (!map) return;
    if (tileLayer) map.removeLayer(tileLayer);
    const dark = prefersDark();
    tileLayer = L.tileLayer(dark ? TILE_DARK : TILE_LIGHT, {
      attribution: ATTRIBUTION, maxZoom: 19, detectRetina: true,
    }).addTo(map);
    tileLayer.bringToBack();
    map.getContainer().classList.toggle('theme-dark', dark);
  }

  /** На обзорном масштабе подписи площадок перекрывают друг друга — оставляем точки. */
  function applyCompact() {
    if (!map) return;
    const zoom = map.getZoom();
    const shouldCompact = zoom < 14.0;
    if (shouldCompact !== compact) {
      compact = shouldCompact;
      map.getContainer().classList.toggle('map-compact', compact);
    }
    // на обзорном масштабе подписи оставляем только площадкам с афишей
    map.getContainer().classList.toggle('map-quiet', zoom < 15.0);
  }

  function setMarkerVisible(entry, visible, hard = false) {
    const element = entry.marker.getElement();

    if (visible) {
      if (!map.hasLayer(entry.marker)) {
        try { entry.marker.addTo(map); } catch (_) { /* уже на карте */ }
      }
      entry.marker.setOpacity(1);
      if (element) {
        element.style.display = '';
        element.style.pointerEvents = '';
      }
      return;
    }

    // мягкое скрытие (кластеры): метка остаётся, но прозрачная
    entry.marker.setOpacity(0);
    if (!element) return;

    if (hard) {
      // жёсткое скрытие (фильтр): убираем с карты совсем
      element.style.display = 'none';
      element.style.pointerEvents = 'none';
      if (map.hasLayer(entry.marker)) {
        try { map.removeLayer(entry.marker); } catch (_) { /* остаётся скрытым */ }
      }
    } else {
      element.style.pointerEvents = 'none';
    }
  }

  /** Собирает маркеры, которые на экране ближе CLUSTER_PX, в один кластер. */
  function renderClusters() {
    // до первого setView у карты нет проекции: центрируем позже, из fit()
    if (!map || !map._loaded) return;
    if (!clusterLayer) clusterLayer = L.layerGroup().addTo(map);
    clusterLayer.clearLayers();

    const entries = [...markers.values()].filter((entry) => !hideEmpty || (countsCache.get(entry.venue.id) || 0) > 0);
    if (map.getZoom() >= CLUSTER_OFF_ZOOM) {
      for (const entry of entries) setMarkerVisible(entry, true);
      return;
    }

    const points = entries.map((entry) => ({
      entry,
      at: map.latLngToContainerPoint([entry.venue.lat, entry.venue.lng]),
    }));

    const used = new Set();
    const groups = [];
    for (const a of points) {
      if (used.has(a.entry.venue.id)) continue;
      used.add(a.entry.venue.id);
      const group = [a];
      for (const b of points) {
        if (used.has(b.entry.venue.id)) continue;
        if (Math.hypot(a.at.x - b.at.x, a.at.y - b.at.y) < CLUSTER_PX) {
          used.add(b.entry.venue.id);
          group.push(b);
        }
      }
      groups.push(group);
    }

    for (const group of groups) {
      const single = group.length === 1;
      for (const item of group) setMarkerVisible(item.entry, single);
      if (single) continue;

      const venues = group.map((g) => g.entry.venue);
      const bounds = L.latLngBounds(venues.map((v) => [v.lat, v.lng]));
      const total = group.reduce((sum, g) => sum + (countsCache.get(g.entry.venue.id) || 0), 0);
      const names = venues.map(labelOf).join(', ');

      L.marker(bounds.getCenter(), {
        icon: L.divIcon({ className: 'pin-wrap', html: clusterHTML(total), iconSize: [0, 0], iconAnchor: [0, 0] }),
        title: `${venues.length} площадки: ${names}`,
        keyboard: true,
        alt: `Кластер из ${venues.length} площадок`,
      })
        .on('click', () => map.fitBounds(bounds, { padding: [80, 80], maxZoom: 15.5, animate: true }))
        .addTo(clusterLayer);
    }
  }

  function scheduleClusters() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      renderClusters();
    });
  }

  let hintEl = null;

  function updateHint() {
    if (!map) return;
    const show = mode === 'events' && map.getZoom() < 13.5 && eventPins.length > 0;
    if (show && !hintEl) {
      hintEl = L.DomUtil.create('div', 'map-hint', map.getContainer());
      hintEl.textContent = 'Приблизьте карту, чтобы открыть события дня';
    }
    if (hintEl) hintEl.hidden = !show;
  }

  /** Одна метка на событие: точки слегка разведены, чтобы не слипались. */
  function renderEventPins() {
    if (!map) return;
    if (!eventLayer) eventLayer = L.layerGroup().addTo(map);
    eventLayer.clearLayers();
    if (mode !== 'events') return;

    // на обзорном масштабе оставляем только время, иначе подписи нечитаемы
    const expanded = map.getZoom() >= 14.5;

    eventPins.forEach((pin, index) => {
      const angle = (index * 137.508) * Math.PI / 180;
      const radius = 0.00016 + (index % 4) * 0.00011;
      const lat = pin.lat + radius * Math.cos(angle);
      const lng = pin.lng + radius * Math.sin(angle) * 1.5;
      const inner = expanded
        ? `<b>${pin.time}</b><span>${escapeHTML(pin.title)}</span>`
        : `<b>${pin.time}</b>`;

      L.marker([lat, lng], {
        icon: L.divIcon({
          className: 'ev-pin-wrap',
          html: `<div class="ev-pin ${expanded ? '' : 'ev-pin--dot'}" style="--c:${pin.accent}">${inner}</div>`,
          iconSize: [0, 0],
          iconAnchor: [0, 0],
        }),
        riseOnHover: true,
        keyboard: true,
        title: `${pin.time} · ${pin.title}`,
        alt: pin.title,
      })
        .on('click', () => onEvent(pin.id))
        .addTo(eventLayer);
    });
  }

  function setEvents(list, handler) {
    onEvent = handler || onEvent;
    eventPins = (list || []).map((e) => {
      const v = e.venue || {};
      return {
        id: e.id,
        title: e.title,
        time: e.time || e.time_note || (e.date_start || '').slice(11, 16),
        lat: v.lat,
        lng: v.lng,
        accent: v.accent || '#3f4bc8',
      };
    }).filter((p) => typeof p.lat === 'number' && typeof p.lng === 'number');
    renderEventPins();
    updateHint();
  }

  function setMode(next) {
    if (!map) return;
    mode = next === 'events' ? 'events' : 'venues';
    if (mode === 'events') {
      for (const entry of markers.values()) setMarkerVisible(entry, false);
      if (clusterLayer) clusterLayer.clearLayers();
    } else {
      for (const entry of markers.values()) {
        entry.marker.setOpacity(1);
        const element = entry.marker.getElement();
        if (element) element.style.pointerEvents = '';
      }
      if (eventLayer) eventLayer.clearLayers();
      renderClusters();
    }
    renderEventPins();
    updateHint();
    if (mode === 'events' && eventPins.length) {
      const bounds = L.latLngBounds(eventPins.map((p) => [p.lat, p.lng]));
      if (bounds.isValid()) map.fitBounds(bounds, { padding: [40, 40], maxZoom: 14, animate: true });
    }
  }

  function init(el, venues, opts) {
    onVenue = (opts && opts.onVenueClick) || (() => {});
    onEvent = (opts && opts.onEventClick) || (() => {});
    map = L.map(el, {
      zoomControl: false,
      attributionControl: true,
      preferCanvas: true,
      zoomSnap: 0.5,
      minZoom: 11,
      maxZoom: 18,
    });
    map.attributionControl.setPrefix('');
    setTiles();

    L.control.zoom({ position: 'topright' }).addTo(map);

    for (const v of venues) {
      const marker = L.marker([v.lat, v.lng], {
        icon: L.divIcon({ className: 'pin-wrap', html: pinHTML(v, 0), iconSize: [0, 0], iconAnchor: [0, 0] }),
        riseOnHover: true,
        keyboard: true,
        title: v.name,
        alt: v.name,
      }).addTo(map);
      marker.on('click', () => onVenue(v.id));
      markers.set(v.id, { marker, venue: v });
    }

    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const handler = () => setTiles();
    if (mq.addEventListener) mq.addEventListener('change', handler);
    else if (mq.addListener) mq.addListener(handler);
    document.addEventListener('afisha:theme', () => setTiles());

    map.on('zoomend', () => { applyCompact(); renderClusters(); renderEventPins(); updateHint(); });
    map.on('moveend', scheduleClusters);
    map.on('click', () => document.dispatchEvent(new CustomEvent('map:blank-click')));

    return map;
  }

  let hideEmpty = false;

  function updateCounts(counts, options = {}) {
    countsCache = counts;
    hideEmpty = !!options.hideZero;
    for (const [id, entry] of markers.entries()) {
      const n = counts.get(id) || 0;
      const { marker, venue } = entry;
      marker.setIcon(L.divIcon({ className: 'pin-wrap', html: pinHTML(venue, n), iconSize: [0, 0], iconAnchor: [0, 0] }));
      setMarkerVisible(entry, !(hideEmpty && n === 0), hideEmpty && n === 0);
    }
    applyCompact();
    renderClusters();
  }

  function fit(venues) {
    if (!map || !venues.length) return;
    const bounds = L.latLngBounds(venues.map((v) => [v.lat, v.lng]));
    map.fitBounds(bounds, { padding: [56, 56], maxZoom: 14.5, animate: false });
    applyCompact();
    renderClusters();
  }

  function recenter(venues) {
    if (!map) return;
    if (userMarker) {
      map.setView(userMarker.getLatLng(), 14.5, { animate: true });
      return;
    }
    fit(venues);
  }

  function showUser(pos) {
    if (!map || !pos) return;
    if (userMarker) userMarker.remove();
    userMarker = L.marker([pos.lat, pos.lng], {
      icon: L.divIcon({ className: 'user-wrap', html: '<div class="user-dot"></div>', iconSize: [0, 0], iconAnchor: [0, 0] }),
      interactive: false,
      zIndexOffset: 500,
    }).addTo(map);
  }

  function invalidate() {
    if (!map) return;
    setTimeout(() => { map.invalidateSize({ animate: false }); renderClusters(); }, 60);
  }

  function focus(id) {
    const entry = markers.get(id);
    if (!map || !entry) return;
    map.setView(entry.marker.getLatLng(), Math.max(map.getZoom(), 15), { animate: true });
    entry.marker.openTooltip?.();
  }

  function stats() {
    const all = [...markers.values()];
    const shown = all.filter((entry) => {
      const el = entry.marker.getElement();
      return map.hasLayer(entry.marker) && el && el.style.display !== 'none';
    });
    return {
      total: all.length,
      visible: hideEmpty
        ? all.filter((entry) => (countsCache.get(entry.venue.id) || 0) > 0).length
        : all.length,
      onMap: shown.length,
      hideEmpty,
    };
  }

  root.AfishaMap = { init, updateCounts, setEvents, setMode, fit, recenter, showUser, invalidate, focus, prefersDark, stats };
})(window);
