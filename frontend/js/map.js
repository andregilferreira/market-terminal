// Live map (Leaflet + OpenStreetMap tiles) with toggleable layers. Exposed as the `LiveMap` global.
// Layers poll only while the map is open and the browser tab is visible, and ask only for the visible area.
// Persisted in localStorage: bba.map.view ({lat, lng, zoom}) and bba.map.layers ({flights: true, ships: true, trains: true}).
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

  // A ship: a narrow hull pointing along its heading (or course), or a dot when it is stopped or has no direction.
  const Ship = L.CircleMarker.extend({
    _updatePath() {
      const r = this._renderer;
      if (!r._drawing || this._empty()) return;
      const dir = this.options.direction;
      if (dir === null) {
        r._updateCircle(this);
        return;
      }
      const ctx = r._ctx, p = this._point, s = this._radius;
      ctx.save();
      ctx.translate(p.x, p.y);
      ctx.rotate((dir * Math.PI) / 180);
      ctx.beginPath();
      ctx.moveTo(0, -s);
      ctx.lineTo(s * 0.45, -s * 0.2);
      ctx.lineTo(s * 0.45, s * 0.8);
      ctx.lineTo(-s * 0.45, s * 0.8);
      ctx.lineTo(-s * 0.45, -s * 0.2);
      ctx.closePath();
      ctx.restore();
      r._fillStroke(ctx, this);
    },
  });
  // A train: a small square, so it reads apart from aircraft arrows and ship hulls in any color.
  const Train = L.CircleMarker.extend({
    _updatePath() {
      const r = this._renderer;
      if (!r._drawing || this._empty()) return;
      const ctx = r._ctx, p = this._point, s = this._radius * 0.75;
      ctx.beginPath();
      ctx.rect(p.x - s, p.y - s, s * 2, s * 2);
      r._fillStroke(ctx, this);
    },
  });

  function shipDirection(s) {
    if (s.speed_kn === null || s.speed_kn < 0.5) return null;
    return s.heading !== null ? s.heading : s.course;
  }

  function sourceLink(data, name) {
    const a = el("a", "", name);
    a.href = data.url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }

  function popupBox(title, subtitle, rows) {
    const box = el("div", "map-popup");
    box.append(el("strong", "num", title));
    if (subtitle) box.append(el("div", "muted", subtitle));
    const dl = el("dl");
    rows.forEach(([k, v]) => dl.append(el("dt", "", k), el("dd", "num", v)));
    box.append(dl);
    return box;
  }

  function shipPopup(s) {
    const ago = Math.max(0, Math.round((Date.now() / 1000 - s.time) / 60));
    const rows = [
      ["Type", s.type || "–"],
      ["Status", s.status || "–"],
      ["Speed", s.speed_kn === null ? "–" : s.speed_kn.toFixed(1) + " kn"],
      ["Course", s.course === null ? "–" : fmtInt(s.course) + "°"],
      ["Destination", s.destination || "–"],
    ];
    if (s.draught_m) rows.push(["Draught", s.draught_m.toFixed(1) + " m"]);
    if (s.length_m) rows.push(["Length", fmtInt(s.length_m) + " m"]);
    rows.push(["MMSI", String(s.mmsi)]);
    if (s.imo) rows.push(["IMO", String(s.imo)]);
    rows.push(["Last report", ago < 1 ? "just now" : ago + " min ago"]);
    return popupBox(s.name || "MMSI " + s.mmsi, s.callsign ? "Call sign " + s.callsign : "", rows);
  }

  function trainPopup(t) {
    const delay = t.delay_min === null ? "–" : t.delay_min === 0 ? "on time"
      : Math.abs(t.delay_min) + " min " + (t.delay_min > 0 ? "late" : "early");
    const speed = t.speed_kmh === null ? "–"
      : t.region === "us" ? fmtInt(t.speed_kmh / 1.609344) + " mph" : fmtInt(t.speed_kmh) + " km/h";
    const ago = Math.max(0, Math.round((Date.now() / 1000 - t.time) / 60));
    const rows = [
      ["From", t.origin || "–"],
      ["To", t.destination || "–"],
      ["Speed", speed],
      ["Delay", delay],
    ];
    if (t.next_stop) rows.push(["Next stop", t.next_stop]);
    if (t.last_stop) rows.push(["Last stop", t.last_stop]);
    if (t.category && t.category !== "Passenger") rows.push(["Kind", t.category]);
    rows.push(["Last report", ago < 1 ? "just now" : ago + " min ago"]);
    const title = t.region === "us" ? t.name + " " + t.number : t.name;
    return popupBox(title, t.operator, rows);
  }

  function flightPopup(f) {
    return popupBox(f.callsign || f.icao24.toUpperCase(), f.country, [
      ["Altitude", f.altitude_m === null ? "–" : fmtInt(f.altitude_m * 3.28084) + " ft"],
      ["Speed", f.speed_ms === null ? "–" : fmtInt(f.speed_ms * 1.94384) + " kn"],
      ["Heading", f.heading === null ? "–" : fmtInt(f.heading) + "°"],
      ["Vertical", f.vertical_ms === null || Math.abs(f.vertical_ms) < 0.5 ? "level"
        : (f.vertical_ms > 0 ? "+" : "−") + fmtInt(Math.abs(f.vertical_ms) * 196.85) + " ft/min"],
      ["Squawk", f.squawk || "–"],
      ["ICAO 24", f.icao24],
    ]);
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
        const left = data.remaining === null ? "" : ", " + fmtInt(data.remaining) + " free credits left today";
        const every = data.credits === 1 ? "every minute" : "every " + data.credits + " min";
        return [sourceLink(data, "OpenSky Network"), " (updates " + every + left + ")"];
      },
    },
    ships: {
      label: "Ships",
      color: "--series-2",
      fetch: (bbox) => Api.ships(bbox),
      items: (data) => data.ships,
      key: (s) => s.mmsi,
      marker: (s, style) => new Ship([s.lat, s.lon], { ...style, radius: 6, direction: shipDirection(s) }),
      popup: shipPopup,
      status: (data) => {
        const shown = fmtInt(data.ships.length) + " ships";
        // The server sends the most recent few thousand; say so instead of silently dropping the rest.
        return data.total > data.ships.length ? shown + " of " + fmtInt(data.total) + " (zoom in for all)" : shown;
      },
      source: (data) => [sourceLink(data, data.source), data.configured ? "" : " (Baltic Sea only)"],
      // Extra lines under the status: setup steps without a key, or why the aisstream view is still filling in.
      note: (data) => {
        if (!data.configured) {
          const a = el("a", "", "aisstream.io");
          a.href = "https://aisstream.io";
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          return ["Worldwide ships need a free key: sign in at ", a, ", create an API key, put it in .env as ",
                  el("code", "", "AISSTREAM_API_KEY"), " and restart the server."];
        }
        if (data.error) return [data.error + "."];
        if (data.started && Date.now() / 1000 - data.started < 300) {
          return ["Ships appear as they report: moving ones within seconds, anchored ones within a few minutes."];
        }
        return null;
      },
    },
    trains: {
      label: "Trains",
      color: "--text",
      fetch: (bbox) => Api.trains(bbox),
      items: (data) => data.trains,
      key: (t) => t.id,
      marker: (t, style) => new Train([t.lat, t.lon], { ...style, radius: 6 }),
      popup: trainPopup,
      status: (data) => fmtInt(data.trains.length) + " trains",
      source: (data) => {
        const parts = [];
        data.sources.forEach((s, i) => parts.push(i ? ", " : "", sourceLink(s, s.name)));
        parts.push(" (US, Canada and Finland only" + (data.failed.length ? "; " + data.failed.join(", ") + " not answering" : "") + ")");
        return parts;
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
  const enabled = { flights: true, ships: true, trains: true, ...load("map.layers", {}) };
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

  // Map types (one at a time) and overlays (any number), picked from Leaflet's layers control and remembered.
  // All free tile services; each asks for visible attribution and no bulk downloading.
  const OSM_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
  const BASEMAPS = {
    // "invert" tiles are light-only, so the dark theme inverts them (see .tiles-invert in style.css).
    Standard: () => L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
      { maxZoom: 19, className: "tiles-invert", attribution: OSM_ATTR }),
    Satellite: () => L.layerGroup([
      L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 19, attribution: "Imagery &copy; Esri, Maxar, Earthstar Geographics" }),
      L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 19, attribution: "Labels &copy; Esri" }),
    ]),
    Dark: () => L.tileLayer("https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
      { maxZoom: 19, subdomains: "abcd", attribution: OSM_ATTR + ' &copy; <a href="https://carto.com/attributions">CARTO</a>' }),
    Terrain: () => L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
      { maxZoom: 17, subdomains: "abc", className: "tiles-invert",
        attribution: OSM_ATTR + ', SRTM | <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)' }),
  };
  const OVERLAYS = {
    "Railway tracks": () => L.tileLayer("https://{s}.tiles.openrailwaymap.org/standard/{z}/{x}/{y}.png",
      { maxZoom: 19, subdomains: "abc",
        attribution: '<a href="https://www.openrailwaymap.org/">OpenRailwayMap</a> (CC-BY-SA)' }),
    "Sea marks": () => L.tileLayer("https://tiles.openseamap.org/seamark/{z}/{x}/{y}.png",
      { maxZoom: 18, attribution: '<a href="https://www.openseamap.org/">OpenSeaMap</a>' }),
  };

  function addMapTypes() {
    const bases = {};
    Object.entries(BASEMAPS).forEach(([name, make]) => { bases[name] = make(); });
    const overlays = {};
    Object.entries(OVERLAYS).forEach(([name, make]) => { overlays[name] = make(); });
    const base = bases[load("map.base", "Standard")] ? load("map.base", "Standard") : "Standard";
    bases[base].addTo(map);
    const on = load("map.overlays", []);
    Object.entries(overlays).forEach(([name, layer]) => { if (Array.isArray(on) && on.includes(name)) layer.addTo(map); });
    L.control.layers(bases, overlays, { position: "topright" }).addTo(map);
    map.on("baselayerchange", (e) => save("map.base", e.name));
    const saveOverlays = () => save("map.overlays",
      Object.entries(overlays).filter(([, layer]) => map.hasLayer(layer)).map(([name]) => name));
    map.on("overlayadd overlayremove", saveOverlays);
  }

  function init(container) {
    const view = load("map.view", { lat: 48, lng: 8, zoom: 5 });
    renderer = L.canvas({ padding: 0.2 });
    map = L.map(container, {
      center: [view.lat, view.lng], zoom: view.zoom, minZoom: 2, maxZoom: 12, worldCopyJump: false,
      maxBounds: [[-90, -180], [90, 180]], maxBoundsViscosity: 1, preferCanvas: true,
    });
    addMapTypes();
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
      const note = s.data && !s.message && layer.note && layer.note(s.data);
      if (note) {
        const p = el("p", "map-status-line map-status-note");
        p.append(...note);
        parts.push(p);
      }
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
