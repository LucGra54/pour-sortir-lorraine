let map;
let allEvents = [];
let markersLayer;
let participationState = {}; // { _key: {participate, interested} }
let markerById = {}; // _key -> Leaflet marker
let categoryTree = {}; // { mainCategory: Set(subCategoryFullString) }

let currentViewMode = "browse"; // "browse" | "favorites" | "profile"
let currentSortMode = "date";   // "date" | "distance"

let userLocation = null; // {lat, lon}
let userMarker = null;

// pagination de la liste
let lastFilteredEvents = [];
let listLimit = 20;

/* ===========================
   MAPPING CATÉGORIE → EMOJI
   =========================== */

// On mappe les grandes catégories (avant le "/") en minuscules.
// On reste robuste si le texte varie un peu (sans accents, etc.).
const CATEGORY_ICON_MAP = {
  "bal repas dansant": "💃",
  "bal repas dansant / bals": "💃",

  "cinema": "🎬",
  "cinéma": "🎬",

  "concert musique": "🎵",

  "exposition": "🖼️",

  "fete carnaval kermesse": "🎡",
  "fête carnaval kermesse": "🎡",

  "jeu concours": "🎯",

  "marche brocante vide grenier": "🧺",
  "marché brocante vide grenier": "🧺",

  "randonnee balade visite guidee orientation": "🥾",
  "randonnée balade visite guidée orientation": "🥾",

  "rencontre conference": "🗣️",
  "rencontre conférence": "🗣️",

  "salon foire concours agricole": "🚜",

  "spectacle theatre conte": "🎭",
  "spectacle théâtre conte": "🎭",

  "sport": "⚽",

  "stage ateliers cours": "🛠️"
};

// Retourne l’emoji à partir du texte complet de la catégorie CSV
function getEmojiForCategory(fullCategory) {
  if (!fullCategory) return "📍";

  // Exemple : "Concert musique / Musique du monde traditionnelle"
  const mainPart = fullCategory.split("/")[0].trim().toLowerCase();

  // Essai direct
  if (CATEGORY_ICON_MAP[mainPart]) {
    return CATEGORY_ICON_MAP[mainPart];
  }

  // Essai "contient" (au cas où il y ait des variantes)
  for (const key in CATEGORY_ICON_MAP) {
    if (mainPart.includes(key)) {
      return CATEGORY_ICON_MAP[key];
    }
  }

  // Fallback
  return "📍";
}

/** Charge les événements depuis l'API Flask */
async function loadEvents() {
  const resp = await fetch("/api/events");
  allEvents = await resp.json();

  // Clé unique par événement
  allEvents.forEach((ev, idx) => {
    const base =
      ev.id_local ||
      ev.url_officielle ||
      (ev.titre || "evt");
    const d = ev.date_debut || ev.date_fin || "";
    ev._key = String(base + "_" + d + "_" + idx);
  });
}

/** Initialise la carte Leaflet */
function initMap() {
  map = L.map("map").setView([48.69, 6.18], 10); // Nancy

  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: "&copy; OpenStreetMap"
  }).addTo(map);

  markersLayer = L.layerGroup().addTo(map);

  // Quand on bouge la carte, si "Zone visible" est cochée, on réapplique les filtres
  map.on("moveend", () => {
    const cb = document.getElementById("filter-map-bounds");
    if (cb && cb.checked) {
      applyFilters();
    }
  });
}

/** Construit l'arborescence catégorie / sous-catégorie */
function buildCategoryTree() {
  categoryTree = {};
  allEvents.forEach(ev => {
    const full = (ev.categorie_type || ev.categorie || "").trim();
    if (!full) return;
    const parts = full.split("/");
    const main = parts[0].trim();
    const hasSub = parts.length > 1;

    if (!categoryTree[main]) {
      categoryTree[main] = new Set();
    }
    if (hasSub) {
      categoryTree[main].add(full);
    }
  });
}

/** Remplit les menus de catégories */
function populateCategoryFilters() {
  const mainSelect = document.getElementById("filter-type");
  const subSelect = document.getElementById("filter-subtype");
  if (!mainSelect || !subSelect) return;

  buildCategoryTree();

  while (mainSelect.options.length > 1) mainSelect.remove(1);
  while (subSelect.options.length > 1) subSelect.remove(1);
  subSelect.disabled = true;

  const mains = Object.keys(categoryTree).sort((a, b) =>
    a.localeCompare(b, "fr")
  );
  mains.forEach(main => {
    const opt = document.createElement("option");
    opt.value = main;
    opt.textContent = main;
    mainSelect.appendChild(opt);
  });
}

/** MAJ des sous-catégories quand la catégorie principale change */
function updateSubcategoryOptions() {
  const mainSelect = document.getElementById("filter-type");
  const subSelect = document.getElementById("filter-subtype");
  const mainValue = mainSelect.value;

  while (subSelect.options.length > 1) subSelect.remove(1);
  subSelect.value = "";
  subSelect.disabled = true;

  if (!mainValue) return;

  const subsSet = categoryTree[mainValue];
  if (!subsSet || subsSet.size === 0) return;

  const subs = Array.from(subsSet).sort((a, b) => a.localeCompare(b, "fr"));
  subs.forEach(full => {
    const opt = document.createElement("option");
    opt.value = full;
    const parts = full.split("/");
    opt.textContent = parts.length > 1 ? parts.slice(1).join("/").trim() : full;
    subSelect.appendChild(opt);
  });

  subSelect.disabled = false;
}

/** Date event -> true si dans l'intervalle [dateFrom, dateTo] */
function eventMatchesDate(ev, dateFrom, dateTo) {
  if (!dateFrom && !dateTo) return true;

  const start = ev.date_debut || ev.date_fin;
  const end = ev.date_fin || ev.date_debut;

  if (!start && !end) return true;

  const s = start || end;
  const e = end || start;

  if (dateFrom && e < dateFrom) return false;
  if (dateTo && s > dateTo) return false;

  return true;
}

/** Emoji selon la catégorie (utilise le mapping ci-dessus) */
function getCategoryIcon(ev) {
  const full = ev.categorie_type || ev.categorie || "";
  return getEmojiForCategory(full);
}

/** Distance (km) entre deux lat/lon */
function distanceKm(lat1, lon1, lat2, lon2) {
  if (lat1 == null || lon1 == null || lat2 == null || lon2 == null) return Infinity;

  const toRad = d => (d * Math.PI) / 180;
  const R = 6371;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  return R * c;
}

/** Parsing de la date (YYYY-MM-DD -> Date) */
function getEventDate(ev) {
  const iso = ev.date_debut || ev.date_fin;
  if (!iso) return null;
  const parts = iso.split("-");
  if (parts.length !== 3) return null;
  const y = parseInt(parts[0], 10);
  const m = parseInt(parts[1], 10);
  const d = parseInt(parts[2], 10);
  if (isNaN(y) || isNaN(m) || isNaN(d)) return null;
  return new Date(y, m - 1, d);
}
function isEventPast(ev) {
  const d = getEventDate(ev);
  if (!d) return false;

  const today = new Date();
  const todayMid = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const evMid = new Date(d.getFullYear(), d.getMonth(), d.getDate());

  return evMid < todayMid;
}

/** Applique tous les filtres + tri + vue, puis (re)render carte + liste */
function applyFilters() {
  const mainTypeFilter = document.getElementById("filter-type").value;
  const subTypeFilter = document.getElementById("filter-subtype").value;
  const cityFilter = document.getElementById("filter-city").value.trim().toLowerCase();
  const dateFrom = document.getElementById("filter-date-from").value;
  const dateTo = document.getElementById("filter-date-to").value;
  const radiusSelect = document.getElementById("filter-radius");
  const radiusValue = radiusSelect ? radiusSelect.value : "";
  const radiusKm = radiusValue ? parseFloat(radiusValue) : NaN;

  const boundsCheckbox = document.getElementById("filter-map-bounds");
  const useBounds = boundsCheckbox && boundsCheckbox.checked && map;

  const sortMode = currentSortMode;
  const showPastOnly = sortMode === "past";

  let filtered = allEvents.filter(ev => {
    const fullCat = (ev.categorie_type || ev.categorie || "").trim();
    const mainCat = fullCat ? fullCat.split("/")[0].trim() : "";

    if (mainTypeFilter && mainCat !== mainTypeFilter) return false;
    if (subTypeFilter && fullCat !== subTypeFilter) return false;

    if (cityFilter) {
      const v = (ev.ville || ev.ville_detail || ev.ville_listing || "").toLowerCase();
      if (!v.includes(cityFilter)) return false;
    }

    if (!eventMatchesDate(ev, dateFrom, dateTo)) return false;

    const past = isEventPast(ev);

    // Mode "Événements passés" : on garde UNIQUEMENT le passé
    if (showPastOnly) {
      if (!past) return false;
    } else {
      // Tous les autres modes : on exclut le passé
      if (past) return false;
    }

    return true;
  });

  // Filtre rayon autour de la géoloc
  if (!isNaN(radiusKm) && userLocation) {
    filtered = filtered.filter(ev => {
      const d = distanceKm(userLocation.lat, userLocation.lon, ev.lat, ev.lon);
      return d <= radiusKm;
    });
  }

  // Filtre "Zone visible" (bbox de la carte)
  if (useBounds) {
    const bounds = map.getBounds();
    filtered = filtered.filter(ev => {
      if (ev.lat == null || ev.lon == null) return false;
      return bounds.contains([ev.lat, ev.lon]);
    });
  }

  // Vue "favoris"
  if (currentViewMode === "favorites") {
    filtered = filtered.filter(ev => {
      const s = participationState[ev._key];
      return s && (s.participate || s.interested);
    });
  }

  // Ajout distance si géoloc
  let sorted = [...filtered];
  if (userLocation) {
    sorted.forEach(ev => {
      ev._distanceKm = distanceKm(userLocation.lat, userLocation.lon, ev.lat, ev.lon);
    });
  }

  // TRI
  if (sortMode === "distance" && userLocation) {
    // Tri par distance
    sorted.sort((a, b) => {
      const da = a._distanceKm;
      const db = b._distanceKm;
      if (!isFinite(da) && !isFinite(db)) return 0;
      if (!isFinite(da)) return 1;
      if (!isFinite(db)) return -1;
      if (da !== db) return da - db;
      const ad = a.date_debut || a.date_fin || "9999-12-31";
      const bd = b.date_debut || b.date_fin || "9999-12-31";
      return ad.localeCompare(bd);
    });
  } else if (sortMode === "past") {
    // Vue événements passés : du plus récent au plus ancien
    sorted.sort((a, b) => {
      const ad = a.date_debut || a.date_fin || "0000-01-01";
      const bd = b.date_debut || b.date_fin || "0000-01-01";
      return bd.localeCompare(ad); // DESC
    });
  } else {
    // "date" ou "foryou" -> tri par date croissante (prochains d'abord)
    sorted.sort((a, b) => {
      const ad = a.date_debut || a.date_fin || "9999-12-31";
      const bd = b.date_debut || b.date_fin || "9999-12-31";
      return ad.localeCompare(bd);
    });
  }

  // Pagination : reset à 20 à chaque changement de filtres / tri
  lastFilteredEvents = sorted;
  listLimit = 20;

  updateFiltersSummary();
  renderMarkersGrouped(sorted);

  if (currentViewMode === "profile") {
    renderProfile();
  } else {
    renderList(sorted);
  }
}

/** Résumé des filtres actifs */
function updateFiltersSummary() {
  const mainTypeFilter = document.getElementById("filter-type").value;
  const subTypeFilter = document.getElementById("filter-subtype").value;
  const cityFilter = document.getElementById("filter-city").value.trim();
  const dateFrom = document.getElementById("filter-date-from").value;
  const dateTo = document.getElementById("filter-date-to").value;
  const radiusSelect = document.getElementById("filter-radius");
  const radiusValue = radiusSelect ? radiusSelect.value : "";
  const boundsCheckbox = document.getElementById("filter-map-bounds");
  const useBounds = boundsCheckbox && boundsCheckbox.checked;

  const parts = [];
  if (mainTypeFilter) parts.push(mainTypeFilter);
  if (subTypeFilter) {
    const p = subTypeFilter.split("/");
    parts.push(p.length > 1 ? p.slice(1).join("/").trim() : subTypeFilter);
  }
  if (cityFilter) parts.push("Autour de " + cityFilter);
  if (radiusValue) parts.push("Rayon " + radiusValue + " km");
  if (useBounds) parts.push("Zone visible");
  if (dateFrom || dateTo) {
    if (dateFrom && dateTo && dateFrom === dateTo) {
      parts.push("Le " + dateFrom);
    } else {
      parts.push("Du " + (dateFrom || "...") + " au " + (dateTo || "..."));
    }
  }

  const summary = parts.length ? parts.join(" • ") : "aucun";
  document.getElementById("filters-summary").textContent =
    "Filtres actifs : " + summary;
}

/** Regroupe les événements par lieu et crée des markers emoji */
function renderMarkersGrouped(events) {
  markersLayer.clearLayers();
  markerById = {};

  const groups = {}; // key -> {lat, lon, events: []}

  events.forEach(ev => {
    if (ev.lat == null || ev.lon == null) return;

    const key = `${ev.lat.toFixed(5)},${ev.lon.toFixed(5)}`;
    if (!groups[key]) {
      groups[key] = { lat: ev.lat, lon: ev.lon, events: [] };
    }
    groups[key].events.push(ev);
  });

  const groupList = Object.values(groups);

  groupList.forEach(g => {
    g.events.sort((a, b) => {
      const da = a.date_debut || a.date_fin || "9999-12-31";
      const db = b.date_debut || b.date_fin || "9999-12-31";
      return da.localeCompare(db);
    });
  });

  groupList.forEach(group => {
    const { lat, lon, events: evs } = group;
    if (!evs.length) return;

    const mainCats = new Set(
      evs
        .map(e =>
          (e.categorie_type || e.categorie || "")
            .split("/")[0]
            .trim()
            .toLowerCase()
        )
        .filter(Boolean)
    );

    let emoji;
    if (mainCats.size === 1) {
      emoji = getCategoryIcon(evs[0]);
    } else {
      emoji = "📍";
    }

    const icon = L.divIcon({
      html: emoji,
      className: "emoji-marker",
      iconSize: [32, 32],
      iconAnchor: [16, 32],
      popupAnchor: [0, -32]
    });

    const marker = L.marker([lat, lon], { icon });

    let popupHtml;
    if (evs.length === 1) {
      const e = evs[0];
      popupHtml = `
        <strong>${e.titre || "(Sans titre)"}</strong><br/>
        ${(e.ville || e.ville_detail || e.ville_listing || "")}<br/>
        <small>${e.date_quand_ou || e.date_texte_listing || ""}</small>
      `;
    } else {
      const ville =
        evs[0].ville || evs[0].ville_detail || evs[0].ville_listing || "";
      popupHtml = `
        <strong>${ville || "Plusieurs événements"}</strong><br/>
        ${evs.length} événements à cet endroit<br/>
        <small>Clique pour voir le détail</small>
      `;
    }
    marker.bindPopup(popupHtml);

    marker.on("click", () => {
      openEventPanel(evs[0], evs, 0);
      scrollToEventInList(evs[0]);
    });

    markersLayer.addLayer(marker);

    evs.forEach(e => {
      if (e._key) {
        markerById[e._key] = marker;
      }
    });
  });

  if (userLocation) {
    showUserMarker();
  }
}

/** Liste de droite : groupée par date (si tri date) ou triée simple (distance) */
function renderList(events) {
  const container = document.getElementById("events-list");
  const titleEl = document.getElementById("sidebar-title");

  titleEl.textContent =
    currentViewMode === "favorites" ? "Mes favoris" : "Événements";

  container.innerHTML = "";

  const total = events.length;
  const visible = events.slice(0, listLimit);

  if (currentSortMode === "distance" && userLocation) {
    // Vue simple, tri par distance
    visible.forEach(ev => {
      const card = buildEventCard(ev);
      container.appendChild(card);
    });
  } else {
    // Tri par date -> on regroupe : Aujourd’hui / Demain / Ce week-end / Plus tard
const sections = {
    past: [],
    today: [],
    tomorrow: [],
    weekend: [],
    later: []
  };

  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());

  visible.forEach(ev => {
    const d = getEventDate(ev);
    if (!d) {
      sections.later.push(ev);
      return;
    }
    const dayOnly = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    const diffDays = Math.round(
      (dayOnly.getTime() - today.getTime()) / (1000 * 60 * 60 * 24)
    );
    const dow = dayOnly.getDay(); // 0 = dimanche, 6 = samedi

    if (diffDays < 0) {
      sections.past.push(ev);
    } else if (diffDays === 0) {
      sections.today.push(ev);
    } else if (diffDays === 1) {
      sections.tomorrow.push(ev);
    } else if (diffDays >= 0 && diffDays <= 6 && (dow === 6 || dow === 0)) {
      sections.weekend.push(ev);
    } else {
      sections.later.push(ev);
    }
  });

  const order = [
    ["today", "Aujourd’hui"],
    ["tomorrow", "Demain"],
    ["weekend", "Ce week-end"],
    ["later", "Plus tard"],
    ["past", "Passés"]
  ];

    order.forEach(([key, label]) => {
      const list = sections[key];
      if (!list || !list.length) return;

      const sec = document.createElement("div");
      sec.className = "list-section";

      const title = document.createElement("div");
      title.className = "list-section-title";
      title.textContent = label;
      sec.appendChild(title);

      list.forEach(ev => {
        const card = buildEventCard(ev);
        sec.appendChild(card);
      });

      container.appendChild(sec);
    });
  }

  // Pagination : bouton "Afficher plus"
  if (total > listLimit && currentViewMode !== "profile") {
    const moreDiv = document.createElement("div");
    moreDiv.className = "list-more";

    const moreBtn = document.createElement("button");
    moreBtn.textContent = `Afficher plus (${Math.min(
      20,
      total - listLimit
    )} de plus)`;
    moreBtn.onclick = () => {
      listLimit += 20;
      renderList(lastFilteredEvents);
    };

    moreDiv.appendChild(moreBtn);
    container.appendChild(moreDiv);
  }

  if (!total && currentViewMode !== "profile") {
    const empty = document.createElement("div");
    empty.textContent =
      currentViewMode === "favorites"
        ? 'Aucun favori pour l\'instant. Clique sur "Je participe" ou "Je suis intéressé" dans une fiche événement.'
        : "Aucun événement trouvé avec ces filtres.";
    empty.style.fontSize = "13px";
    container.appendChild(empty);
  }
}

/** Construit une carte événement (colonne de droite) */
function buildEventCard(ev) {
  const card = document.createElement("div");
  card.className = "event-card";
  card.dataset.key = ev._key;

  const past = isEventPast(ev);
  if (past) {
    card.classList.add("past-event");
  }

  card.onclick = () => {
    openEventPanel(ev, null, 0);
    centerOnEvent(ev);
  };

  // survol -> highlight du marker
  card.addEventListener("mouseenter", () => {
    const marker = markerById[ev._key];
    if (marker && marker._icon) {
      marker._icon.classList.add("marker-highlight");
    }
  });
  card.addEventListener("mouseleave", () => {
    const marker = markerById[ev._key];
    if (marker && marker._icon) {
      marker._icon.classList.remove("marker-highlight");
    }
  });

  // Badge "Événement passé" si besoin
  if (past) {
    const badge = document.createElement("div");
    badge.className = "past-badge";
    badge.textContent = "Événement passé";
    card.appendChild(badge);
  }

  const title = document.createElement("div");
  title.className = "event-card-title";
  title.textContent = ev.titre || "(Sans titre)";

  const meta = document.createElement("div");
  meta.className = "event-card-meta";

  const parts = [];
  const cat = ev.categorie_type || ev.categorie || "";
  if (cat) parts.push(cat);
  const dateStr = ev.date_quand_ou || ev.date_texte_listing || "";
  if (dateStr) parts.push(dateStr);
  const ville = ev.ville || ev.ville_detail || ev.ville_listing || "";
  if (ville) parts.push(ville);

  // distance si dispo
  if (userLocation && typeof ev._distanceKm === "number" && isFinite(ev._distanceKm)) {
    const d = Math.round(ev._distanceKm * 10) / 10;
    parts.push(`${d} km`);
  }

  parts.forEach(p => {
    const span = document.createElement("span");
    span.textContent = p;
    meta.appendChild(span);
  });

  card.appendChild(title);
  card.appendChild(meta);

  const state =
    participationState[ev._key] || { participate: false, interested: false };
  if (state.participate || state.interested) {
    const tagsContainer = document.createElement("div");
    tagsContainer.className = "event-card-tags";

    if (state.participate) {
      const t = document.createElement("span");
      t.className = "tag-pill participe";
      t.textContent = "✅ Je participe";
      tagsContainer.appendChild(t);
    }
    if (state.interested) {
      const t = document.createElement("span");
      t.className = "tag-pill interesse";
      t.textContent = "⭐ Intéressé";
      tagsContainer.appendChild(t);
    }

    card.appendChild(tagsContainer);
  }

  return card;
}


/** Vue Profil : stats simples */
function renderProfile() {
  const container = document.getElementById("events-list");
  const titleEl = document.getElementById("sidebar-title");
  titleEl.textContent = "Mon profil";

  container.innerHTML = "";

  let totalParticipate = 0;
  let totalInterested = 0;

  allEvents.forEach(ev => {
    const s = participationState[ev._key];
    if (!s) return;
    if (s.participate) totalParticipate++;
    if (s.interested) totalInterested++;
  });

  const block = document.createElement("div");
  block.className = "profile-block";
  block.innerHTML = `
    <h3>Mon activité</h3>
    <p>Événements marqués "Je participe" : <strong>${totalParticipate}</strong></p>
    <p>Événements marqués "Je suis intéressé" : <strong>${totalInterested}</strong></p>
    <p style="margin-top:8px;font-size:12px;color:#555;">(Données stockées uniquement dans votre session actuelle pour ce prototype.)</p>
  `;

  container.appendChild(block);
}

/** Centre la carte sur l'événement s'il a un marker */
function centerOnEvent(ev) {
  if (!ev._key) return;
  const marker = markerById[ev._key];
  if (!marker) return;
  const latlng = marker.getLatLng();
  map.setView(latlng, 14);
  marker.openPopup();
}

/** Scroll la liste jusqu'à la carte correspondant à ev */
function scrollToEventInList(ev) {
  const container = document.getElementById("events-list");
  const card = container.querySelector(`.event-card[data-key="${ev._key}"]`);
  if (card) {
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    card.classList.add("highlight-card");
    setTimeout(() => card.classList.remove("highlight-card"), 800);
  }
}

/** Ouvre le panneau fiche événement (avec ruban si groupe) */
function openEventPanel(ev, groupEvents = null, initialIndex = 0) {
  const panel = document.getElementById("event-panel");
  const content = document.getElementById("event-panel-content");
  panel.classList.remove("hidden");

  const eventsGroup = groupEvents && groupEvents.length ? groupEvents : [ev];
  let currentIndex = Math.min(initialIndex, eventsGroup.length - 1);

  function render(index) {
    const e = eventsGroup[index];
    const total = eventsGroup.length;
    const state =
      participationState[e._key] || { participate: false, interested: false };
    const hasCarousel = total > 1;
    const icon = getCategoryIcon(e);

    content.innerHTML = `
      ${hasCarousel ? `
        <div class="event-panel-section event-carousel-header">
          <button id="btn-group-prev" class="btn-pill" style="flex:0 0 auto;max-width:80px;">◀</button>
          <div style="flex:1;text-align:center;">
            Événement ${index + 1} / ${total}
          </div>
          <button id="btn-group-next" class="btn-pill" style="flex:0 0 auto;max-width:80px;">▶</button>
        </div>
        <div class="event-panel-section event-carousel-titles" id="event-carousel-titles"></div>
      ` : ""}

      <span class="badge-category">
        <span class="category-icon">${icon}</span>
        ${e.categorie_type || e.categorie || "Événement"}
      </span>
      <h3>${e.titre || "(Sans titre)"}</h3>
      <div>${e.date_quand_ou || e.date_texte_listing || ""} • ${e.ville || e.ville_detail || e.ville_listing || ""}</div>

      <div class="buttons-participation">
        <button id="btn-participate" class="btn-pill ${state.participate ? "active" : ""}">
          ✅ Je participe
        </button>
        <button id="btn-interested" class="btn-pill ${state.interested ? "active" : ""}">
          ⭐ Je suis intéressé
        </button>
      </div>

      <div class="event-panel-section">
        <h4>Lieu</h4>
        <div>${e.lieu || ""}</div>
        <div>${e.adresse || ""}</div>
        <div>${e.ville || e.ville_detail || e.ville_listing || ""}</div>
      </div>

      <div class="event-panel-section">
        <h4>Tarifs</h4>
        <div>${e.tarifs || "Non communiqué"}</div>
      </div>

      <div class="event-panel-section">
        <h4>Description</h4>
        <div>${e.description_detail || e.description_listing || "Pas de description détaillée."}</div>
      </div>

      <div class="event-panel-section">
        <h4>Liens</h4>
        <div><a href="${e.url_officielle}" target="_blank">Voir la fiche officielle</a></div>
        ${
          e.lat != null && e.lon != null
            ? `<div style="margin-top:4px;">
                 <a href="https://www.google.com/maps/dir/?api=1&destination=${e.lat},${e.lon}" target="_blank">
                   🚗 Itinéraire Google Maps
                 </a>
               </div>`
            : ""
        }
      </div>
    `;

    if (hasCarousel) {
      const prevBtn = document.getElementById("btn-group-prev");
      const nextBtn = document.getElementById("btn-group-next");
      const titlesContainer = document.getElementById("event-carousel-titles");

      if (titlesContainer) {
        titlesContainer.innerHTML = "";
        eventsGroup.forEach((evItem, idx) => {
          const span = document.createElement("div");
          span.className =
            "event-carousel-title" + (idx === index ? " active" : "");
          const smallIcon = getCategoryIcon(evItem);
          span.innerHTML = `<span class="category-icon">${smallIcon}</span>${evItem.titre || "(Sans titre)"}`;
          span.onclick = () => {
            currentIndex = idx;
            render(currentIndex);
          };
          titlesContainer.appendChild(span);
        });
      }

      prevBtn.disabled = index === 0;
      nextBtn.disabled = index === total - 1;

      prevBtn.onclick = () => {
        if (currentIndex > 0) {
          currentIndex -= 1;
          render(currentIndex);
        }
      };
      nextBtn.onclick = () => {
        if (currentIndex < total - 1) {
          currentIndex += 1;
          render(currentIndex);
        }
      };
    }

    const btnPart = document.getElementById("btn-participate");
    const btnInt = document.getElementById("btn-interested");

    btnPart.onclick = () => {
      const s =
        participationState[e._key] || {
          participate: false,
          interested: false
        };
      s.participate = !s.participate;
      participationState[e._key] = s;
      btnPart.classList.toggle("active", s.participate);
      applyFilters();
    };

    btnInt.onclick = () => {
      const s =
        participationState[e._key] || {
          participate: false,
          interested: false
        };
      s.interested = !s.interested;
      participationState[e._key] = s;
      btnInt.classList.toggle("active", s.interested);
      applyFilters();
    };
  }

  render(currentIndex);
}

/** Ferme le panneau fiche */
function closeEventPanel() {
  document.getElementById("event-panel").classList.add("hidden");
}

/** Géoloc utilisateur */
function requestGeolocation() {
  if (!navigator.geolocation) {
    alert("La géolocalisation n'est pas supportée par ce navigateur.");
    return;
  }
  navigator.geolocation.getCurrentPosition(
    pos => {
      userLocation = {
        lat: pos.coords.latitude,
        lon: pos.coords.longitude
      };
      showUserMarker();
      applyFilters();
    },
    err => {
      alert("Impossible de récupérer la position (" + err.message + ").");
    }
  );
}

function showUserMarker() {
  if (!userLocation || !map) return;

  if (userMarker) {
    map.removeLayer(userMarker);
  }

  userMarker = L.circleMarker([userLocation.lat, userLocation.lon], {
    radius: 7,
    color: "#e30613",
    fillColor: "#e30613",
    fillOpacity: 0.9
  });

  userMarker.addTo(map);
  map.setView([userLocation.lat, userLocation.lon], 12);
}

// ---------- INITIALISATION ----------

window.addEventListener("DOMContentLoaded", async () => {
  await loadEvents();
  initMap();
  populateCategoryFilters();
  applyFilters(); // premier affichage

  document.getElementById("filter-type").addEventListener("change", () => {
    updateSubcategoryOptions();
    applyFilters();
  });
  document
    .getElementById("filter-subtype")
    .addEventListener("change", applyFilters);
  document
    .getElementById("filter-city")
    .addEventListener("input", applyFilters);
  document
    .getElementById("filter-date-from")
    .addEventListener("change", applyFilters);
  document
    .getElementById("filter-date-to")
    .addEventListener("change", applyFilters);

  const radiusSelect = document.getElementById("filter-radius");
  if (radiusSelect) {
    radiusSelect.addEventListener("change", applyFilters);
  }

  const boundsCheckbox = document.getElementById("filter-map-bounds");
  if (boundsCheckbox) {
    boundsCheckbox.addEventListener("change", applyFilters);
  }

  document.getElementById("filter-reset").addEventListener("click", () => {
    document.getElementById("filter-type").value = "";
    document.getElementById("filter-subtype").value = "";
    document.getElementById("filter-city").value = "";
    document.getElementById("filter-date-from").value = "";
    document.getElementById("filter-date-to").value = "";
    if (radiusSelect) radiusSelect.value = "";
    if (boundsCheckbox) boundsCheckbox.checked = false;

    updateSubcategoryOptions();
    applyFilters();
  });

  const btnBounds = document.getElementById("btn-reset-bounds");
  if (btnBounds) {
    btnBounds.addEventListener("click", () => {
      const cb = document.getElementById("filter-map-bounds");
      if (cb) cb.checked = false;
      // recentrer sur le département
      map.setView([48.69, 6.18], 10);
      applyFilters();
    });
  }

  document
    .getElementById("event-panel-close")
    .addEventListener("click", closeEventPanel);

  const btnGeo = document.getElementById("btn-geoloc");
  if (btnGeo) {
    btnGeo.addEventListener("click", requestGeolocation);
  }

  // Tri : Date / Distance
  document.querySelectorAll(".sort-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.sort;
      if (mode === "distance" && !userLocation) {
        alert("Active la localisation (📍 Autour de moi) pour trier par distance.");
        return;
      }
      currentSortMode = mode;
      document
        .querySelectorAll(".sort-btn")
        .forEach(b => b.classList.toggle("sort-active", b === btn));
      applyFilters();
    });
  });

  // Onglets bas de page
  document.querySelectorAll(".bottom-nav .nav-item").forEach(btn => {
    btn.addEventListener("click", () => {
      const view = btn.dataset.view;
      currentViewMode = view;

      document
        .querySelectorAll(".bottom-nav .nav-item")
        .forEach(b => b.classList.toggle("nav-active", b === btn));

      applyFilters();
    });
  });
});
