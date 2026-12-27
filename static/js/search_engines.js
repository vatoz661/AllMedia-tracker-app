/* ============================================================
   Kategoriye Özel Arama Motorları (Issue #3)
   ============================================================ */

import { CATEGORIES, state, $, $$, esc, toast, api, actions } from "./core.js";

async function loadSearchEngines() {
  try {
    const data = await api("/api/settings/search-engines");
    state.searchEngines = data.search_engines || {};
    state.defaultSearchEngines = data.defaults || {};
  } catch {
    // Keep existing state if offline/error
  }
}

function buildSearchUrl(template, query) {
  const encoded = encodeURIComponent(String(query || "").trim());
  if (/%s/i.test(template)) {
    return template.replace(/%s/gi, encoded);
  }
  return template + encoded;
}

async function openExternalSearch(engine, title) {
  const q = String(title || "").trim();
  if (!q) {
    toast("Aramak için önce bir isim gir.", "error");
    return;
  }
  const url = buildSearchUrl(engine.url, q);
  try {
    await api("/api/open-external", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
    toast(`${engine.name} açılıyor...`, "info");
  } catch {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

function getEnginesForCategory(cat) {
  return state.searchEngines[cat] || [];
}

function showSearchPopoverForEntry(entry, x, y) {
  const engines = getEnginesForCategory(entry.category);
  if (!engines.length) {
    toast(`${CATEGORIES[entry.category]?.label || "Bu kategori"} için arama motoru tanımlı değil. Ayarlardan ekleyebilirsin.`, "info");
    state.settingsSeCategory = entry.category;
    actions.switchView("settings");
    return;
  }
  if (engines.length === 1) {
    openExternalSearch(engines[0], entry.title);
    return;
  }

  const pop = $("#searchEnginePopover");
  $("#sepTitle").textContent = ` ${entry.title}`;
  $("#sepCustomizeBtn").dataset.cat = entry.category;
  $("#sepList").innerHTML = engines.map((eng, idx) => `
    <button type="button" class="sep-btn" data-sep-idx="${idx}">
      <span>${esc(eng.name)}</span>
      <span style="font-size:11px;color:var(--text-dim)">↗</span>
    </button>`).join("");

  pop.style.display = "block";
  const pw = pop.offsetWidth || 240;
  const ph = pop.offsetHeight || 140;
  const left = Math.min(window.innerWidth - pw - 12, Math.max(12, x + 8));
  const top = Math.min(window.innerHeight - ph - 12, Math.max(12, y + 8));
  pop.style.left = `${left}px`;
  pop.style.top = `${top}px`;

  pop.querySelectorAll("[data-sep-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const eng = engines[Number(btn.dataset.sepIdx)];
      hideSearchPopover();
      if (eng) openExternalSearch(eng, entry.title);
    });
  });
}

function hideSearchPopover() {
  $("#searchEnginePopover").style.display = "none";
}

function renderModalSearchStrip() {
  const wrap = $("#modalSearchStrip");
  if (!wrap) return;
  const title = $("#fTitle").value.trim();
  const engines = getEnginesForCategory(state.modalCategory);
  if (!title || !engines.length) {
    wrap.innerHTML = "";
    return;
  }
  wrap.innerHTML = engines.map((eng, idx) =>
    `<button type="button" class="se-chip-btn" data-modal-se-idx="${idx}" title="${esc(buildSearchUrl(eng.url, title))}"><i>search</i> ${esc(eng.name)} ↗</button>`
  ).join("");
  wrap.querySelectorAll("[data-modal-se-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const eng = engines[Number(btn.dataset.modalSeIdx)];
      if (eng) openExternalSearch(eng, $("#fTitle").value.trim());
    });
  });
}


const SE_SAMPLE_BY_CAT = {
  game: "Elden Ring",
  movie: "Dune",
  series: "Severance",
  anime: "Frieren",
  manga: "Bakapple",
  book: "Dune",
};

async function saveSearchEngines() {
  try {
    const res = await api("/api/settings/search-engines", {
      method: "PUT",
      body: JSON.stringify({ search_engines: state.searchEngines }),
    });
    state.searchEngines = res.search_engines;
    renderSearchEnginesSettings();
    toast("Arama motorları kaydedildi ✓", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderSearchEnginesSettings() {
  const cat = state.settingsSeCategory;
  $$("#seCatTabs .pill").forEach((p) => {
    p.classList.toggle("active", p.dataset.seCat === cat);
  });

  const list = state.searchEngines[cat] || [];
  const sample = SE_SAMPLE_BY_CAT[cat] || "Ornek";
  const wrap = $("#seList");

  if (!list.length) {
    wrap.innerHTML = `<div style="color:var(--text-muted);font-size:13px;padding:12px;border:1px dashed var(--border);border-radius:10px">Bu kategori için arama motoru yok. Aşağıdan yeni bir URL şablonu ekleyebilirsin.</div>`;
    return;
  }

  wrap.innerHTML = list.map((eng, idx) => `
    <div class="se-item" data-se-idx="${idx}">
      <div class="se-item-main">
        <div class="se-item-name">
          <span>${esc(eng.name)}</span>
          ${idx === 0 ? `<span class="se-primary-badge">Varsayılan</span>` : ""}
        </div>
        <div class="se-item-url">${esc(eng.url)}</div>
        <div class="se-item-preview">Örnek (${esc(sample)}): ${esc(buildSearchUrl(eng.url, sample))}</div>
      </div>
      <div class="se-item-actions">
        <button type="button" class="btn-secondary btn-xs" data-se-test="${idx}" title="Örnek isimle tarayıcıda test et">Test ↗</button>
        ${idx > 0 ? `<button type="button" class="btn-secondary btn-xs" data-se-move="${idx}" data-dir="-1" title="Yukarı">↑</button>` : ""}
        ${idx < list.length - 1 ? `<button type="button" class="btn-secondary btn-xs" data-se-move="${idx}" data-dir="1" title="Aşağı">↓</button>` : ""}
        <button type="button" class="btn-danger-outline btn-xs" data-se-del="${idx}" title="Sil">✕</button>
      </div>
    </div>`).join("");
}


export function bindSearchEngineEvents() {
  $("#sepCustomizeBtn").addEventListener("click", () => {
    const cat = $("#sepCustomizeBtn").dataset.cat;
    hideSearchPopover();
    if (cat) state.settingsSeCategory = cat;
    actions.switchView("settings");
  });

  $$("#seCatTabs .pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      state.settingsSeCategory = pill.dataset.seCat;
      renderSearchEnginesSettings();
    });
  });

  $("#seAddForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const cat = state.settingsSeCategory;
    const name = $("#seNewName").value.trim();
    const url = $("#seNewUrl").value.trim();
    if (!url) return;
    if (!/^https?:\/\//i.test(url)) {
      toast("URL http:// veya https:// ile başlamalı.", "error");
      return;
    }
    const list = [...(state.searchEngines[cat] || [])];
    list.push({
      id: `se_${cat}_${Date.now().toString(36)}`,
      name: name || url.replace(/^https?:\/\/(www\.)?/i, "").split("/")[0],
      url,
    });
    state.searchEngines[cat] = list;
    $("#seNewName").value = "";
    $("#seNewUrl").value = "";
    await saveSearchEngines();
  });

  $("#seList").addEventListener("click", async (ev) => {
    const cat = state.settingsSeCategory;
    const list = [...(state.searchEngines[cat] || [])];

    const testBtn = ev.target.closest("[data-se-test]");
    if (testBtn) {
      const eng = list[Number(testBtn.dataset.seTest)];
      if (eng) openExternalSearch(eng, SE_SAMPLE_BY_CAT[cat] || "Test");
      return;
    }

    const moveBtn = ev.target.closest("[data-se-move]");
    if (moveBtn) {
      const idx = Number(moveBtn.dataset.seMove);
      const nextIdx = idx + Number(moveBtn.dataset.dir);
      if (nextIdx >= 0 && nextIdx < list.length) {
        [list[idx], list[nextIdx]] = [list[nextIdx], list[idx]];
        state.searchEngines[cat] = list;
        await saveSearchEngines();
      }
      return;
    }

    const delBtn = ev.target.closest("[data-se-del]");
    if (delBtn) {
      const idx = Number(delBtn.dataset.seDel);
      list.splice(idx, 1);
      state.searchEngines[cat] = list;
      await saveSearchEngines();
    }
  });

  $("#btnResetSearchEngines").addEventListener("click", async () => {
    const cat = state.settingsSeCategory;
    if (!confirm(`${CATEGORIES[cat].label} kategorisinin arama motorları varsayılanlara döndürülsün mü?`)) return;
    state.searchEngines[cat] = structuredClone(state.defaultSearchEngines[cat] || []);
    await saveSearchEngines();
  });

  // YouTube Archive events
}

export {
  loadSearchEngines,
  buildSearchUrl,
  openExternalSearch,
  getEnginesForCategory,
  showSearchPopoverForEntry,
  hideSearchPopover,
  renderModalSearchStrip,
  renderSearchEnginesSettings,
};
