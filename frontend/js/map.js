// Live map (Leaflet + OpenStreetMap tiles) with toggleable layers. Exposed as the `LiveMap` global.
// Layers poll only while the map is open and the browser tab is visible, and ask only for the visible area.
// Persisted in localStorage: bba.map.view ({lat, lng, zoom}) and bba.map.layers ({flights: true, ...}).
var LiveMap = (function () {
  const POLL_MS = 60 * 1000;  // timer tick, and the backend cache's lifetime
  const MOVE_DEBOUNCE_MS = 600;

  function load(key, fallback) {
    try {
      const raw = localStorage.getItem("bba." + key);
      return raw === null ? fallback : JSON.parse(raw);
    } catch (e) {
      return fallback;
    }
  }
  function save(key, value) {
    try { localStorage.setItem("bba." + key, JSON.stringify(value)); } catch (e) { /* ignore */ }
  }
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const fmtInt = (n) => Math.round(n).toLocaleString("en-US");

  // An aircraft drawn as a small arrow pointing along its track. Overrides CircleMarker's canvas drawing
  // (Leaflet 1.9 internals, pinned in index.html); the arrow stays inside the circle so clicks and redraws still fit.
  const Plane = L.CircleMarker.extend({
    _updatePath() {
      const r = this._renderer;
      if (!r._drawing || this._empty()) return;
      const ctx = r._ctx, p = this._point, s = this._radius;
      ctx.save();
      ctx.translate(p.x, p.y);
      ctx.rotate(((this.options.heading || 0) * Math.PI) / 180);
      ctx.beginPath();
      ctx.moveTo(0, -s);
      ctx.lineTo(s * 0.7, s * 0.7);
      ctx.lineTo(0, s * 0.3);
      ctx.lineTo(-s * 0.7, s * 0.7);
      ctx.closePath();
      ctx.restore();
      r._fillStroke(ctx, this);
    },
  });

  function flightPopup(f) {
    const box = el("div", "map-popup");
    box.append(el("strong", "num", f.callsign || f.icao24.toUpperCase()), el("div", "muted", f.country));
    const rows = [
      ["Altitude", f.altitude_m === null ? "–" : fmtInt(f.altitude_m * 3.28084) + " ft"],
      ["Speed", f.speed_ms === null ? "–" : fmtInt(f.speed_ms * 1.94384) + " kn"],
      ["Heading", f.heading === null ? "–" : fmtInt(f.heading) + "°"],
      ["Vertical", f.vertical_ms === null || Math.abs(f.vertical_ms) < 0.5 ? "level"
        : (f.vertical_ms > 0 ? "+" : "−") + fmtInt(Math.abs(f.vertical_ms) * 196.85) + " ft/min"],
      ["Squawk", f.squawk || "–"],
      ["ICAO 24", f.icao24],
    ];
    const dl = el("dl");
    rows.forEach(([k, v]) => dl.append(el("dt", "", k), el("dd", "num", v)));
    box.append(dl);
    return box;
  }

  // Each layer: how to fetch the visible box, and how to turn one item into a marker and popup.
  const LAYERS = {
    flights: {
      label: "Flights",
      color: "--accent",
      fetch: (bbox) => Api.flights(bbox),
      items: (data) => data.flights,
      key: (f) => f.icao24,
      marker: (f, style) => new Plane([f.lat, f.lon], { ...style, radius: 6, heading: f.heading }),
      popup: flightPopup,
      // OpenSky's anonymous allowance is ~400 credits a day: wait a minute per credit an update costs, so an open
      // map spends about one credit a minute whatever the zoom. Panning to a new area still updates at once.
      interval: (data) => data.credits * POLL_MS,
      status: (data) => fmtInt(data.flights.length) + " aircraft in the air",
      source: (data) => {
        const a = el("a", "", "OpenSky Network");
        a.href = data.url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        const left = data.remaining === null ? "" : ", " + fmtInt(data.remaining) + " free credits left today";
        const every = data.credits === 1 ? "every minute" : "every " + data.credits + " min";
        return [a, " (updates " + every + left + ")"];
      },
    },
  };

  let map = null;
  let renderer = null;
  let toolbar = null;
  let statusBox = null;
  let isOpen = false;
  let timer = null;
  let moveTimer = null;
  const enabled = { flights: true, ...load("map.layers", {}) };
  // name -> {group, seq, data, fetchedAt, items: Map(key -> item), pausedUntil, message}
  const live = {};
  let selected = null;  // {layer, key, popup}

  function styleFor(name) {
    const color = cssVar(LAYERS[name].color);
    return { renderer, color: cssVar("--panel"), weight: 1, fillColor: color, fillOpacity: 0.95 };
  }

  function bbox() {
    const b = map.getBounds();
    const clamp = (v, lim) => Math.max(-lim, Math.min(lim, v));
    return [clamp(b.getSouth(), 90), clamp(b.getWest(), 180), clamp(b.getNorth(), 90), clamp(b.getEast(), 180)]
      .map((v) => v.toFixed(2)).join(",");
  }

  function init(container) {
    const view = load("map.view", { lat: 48, lng: 8, zoom: 5 });
    renderer = L.canvas({ padding: 0.2 });
    map = L.map(container, {
      center: [view.lat, view.lng], zoom: view.zoom, minZoom: 2, maxZoom: 12, worldCopyJump: false,
      maxBounds: [[-90, -180], [90, 180]], maxBoundsViscosity: 1, preferCanvas: true,
    });
    // OSM tile usage policy: visible attribution, no bulk downloading, modest zoom range.
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19, noWrap: true,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    Object.keys(LAYERS).forEach((name) => {
      live[name] = { group: L.layerGroup().addTo(map), seq: 0, data: null, fetchedAt: 0, items: new Map(), pausedUntil: 0,
                     message: "" };
    });
    map.on("moveend", () => {
      const c = map.getCenter();
      save("map.view", { lat: +c.lat.toFixed(3), lng: +c.lng.toFixed(3), zoom: map.getZoom() });
      clearTimeout(moveTimer);
      moveTimer = setTimeout(() => refreshAll(true), MOVE_DEBOUNCE_MS);
    });
    map.on("popupclose", (e) => { if (selected && e.popup === selected.popup) selected = null; });
    // Marker colors come from CSS tokens, so redraw when the theme changes.
    new MutationObserver(restyle).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", restyle);
    document.addEventListener("visibilitychange", () => {
      if (!isOpen) return;
      if (document.hidden) stopPolling();
      else startPolling();
    });
  }

  function renderToolbar() {
    toolbar.replaceChildren();
    Object.entries(LAYERS).forEach(([name, layer]) => {
      const btn = el("button", enabled[name] ? "active" : "", layer.label);
      btn.setAttribute("aria-pressed", String(enabled[name]));
      btn.addEventListener("click", () => setLayer(name, !enabled[name]));
      toolbar.append(btn);
    });
  }

  function renderStatus() {
    const parts = [];
    Object.entries(LAYERS).forEach(([name, layer]) => {
      if (!enabled[name]) return;
      const s = live[name];
      const line = el("p", "map-status-line");
      if (s.message) line.append(el("span", "", layer.label + ": " + s.message));
      else if (!s.data) line.append(el("span", "", layer.label + ": loading…"));
      else {
        const when = s.data.time ? new Date(s.data.time * 1000).toLocaleTimeString() : "";
        line.append(el("span", "", layer.status(s.data) + (when ? " · updated " + when : "") + " · "),
                    ...layer.source(s.data));
      }
      parts.push(line);
    });
    if (!parts.length) parts.push(el("p", "map-status-line", "Turn on a layer to see live positions."));
    statusBox.replaceChildren(...parts);
  }

  function draw(name) {
    const layer = LAYERS[name];
    const s = live[name];
    s.group.clearLayers();
    s.items.clear();
    if (!enabled[name] || !s.data) return;
    const style = styleFor(name);
    layer.items(s.data).forEach((item) => {
      const key = layer.key(item);
      s.items.set(key, item);
      const m = layer.marker(item, style);
      m.on("click", () => openPopup(name, key));
      s.group.addLayer(m);
    });
    // Keep a clicked item's details open across refreshes, following it as it moves.
    if (selected && selected.layer === name) {
      const item = s.items.get(selected.key);
      if (item) selected.popup.setLatLng([item.lat, item.lon]).setContent(layer.popup(item));
      else map.closePopup(selected.popup);
    }
  }

  function openPopup(name, key) {
    const item = live[name].items.get(key);
    const popup = L.popup({ autoPan: false }).setLatLng([item.lat, item.lon]).setContent(LAYERS[name].popup(item));
    selected = { layer: name, key, popup };
    popup.openOn(map);
  }

  function restyle() {
    if (map) Object.keys(LAYERS).forEach(draw);
  }

  // `force` skips the layer's own interval (the visible area changed, or the layer was just turned on).
  async function refresh(name, force) {
    const s = live[name];
    const layer = LAYERS[name];
    if (!enabled[name] || Date.now() < s.pausedUntil) return;
    if (!force && s.data && layer.interval && Date.now() - s.fetchedAt < layer.interval(s.data) - 1000) return;
    const seq = ++s.seq;
    try {
      const data = await layer.fetch(bbox());
      if (seq !== s.seq) return;
      s.data = data;
      s.fetchedAt = Date.now();
      s.message = "";
      draw(name);
    } catch (err) {
      if (seq !== s.seq) return;
      if (err.status === 429) {
        const wait = err.body && err.body.retry_after ? err.body.retry_after * 1000 : POLL_MS * 10;
        s.pausedUntil = Date.now() + wait;
        const until = new Date(s.pausedUntil).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
        s.message = "the free daily limit is used up, updates resume around " + until + ".";
      } else {
        s.fetchedAt = 0;
        s.message = "couldn't load (" + err.message + "). Retrying in a minute.";
      }
    }
    renderStatus();
  }
  function refreshAll(force) {
    if (isOpen) Object.keys(LAYERS).forEach((name) => refresh(name, force));
  }

  function startPolling() {
    stopPolling();
    refreshAll(true);
    timer = setInterval(refreshAll, POLL_MS);
  }
  function stopPolling() {
    clearInterval(timer);
    timer = null;
    clearTimeout(moveTimer);
  }

  function setLayer(name, on) {
    enabled[name] = on;
    save("map.layers", enabled);
    renderToolbar();
    draw(name);
    if (on) refresh(name, true);
    renderStatus();
  }

  return {
    // container: the map element; layersBox/statusEl: where the layer toggles and source/status lines go.
    open(container, layersBox, statusEl, layer) {
      toolbar = layersBox;
      statusBox = statusEl;
      if (!map) init(container);
      if (layer && !enabled[layer]) { enabled[layer] = true; save("map.layers", enabled); }
      isOpen = true;
      map.invalidateSize();  // the container was hidden, so Leaflet measured it as 0×0
      renderToolbar();
      Object.keys(LAYERS).forEach(draw);
      renderStatus();
      if (!document.hidden) startPolling();
    },
    close() {
      isOpen = false;
      stopPolling();
    },
  };
})();
