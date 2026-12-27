/* ============================================================
   Medya Günlüğü — Web RecyclerView (Windowed Virtualization)
   - GridRecyclerView  (GridLayoutManager + ViewHolder DOM Pool)
   - TableRecyclerView (LinearLayoutManager for HLTB Table)
   - Off-screen bitmap & canvas memory reclamation (PC & Android)
   ============================================================ */

/**
 * Releases decoded image bitmaps and canvas backing stores inside a recycled/detached DOM subtree
 * so Gecko (Zen/Firefox), Chromium, and Android WebView reclaim RAM immediately.
 */
export function releaseElementMedia(root) {
  if (!root || root.nodeType !== 1) return;
  const imgs = root.querySelectorAll("img");
  for (let i = 0; i < imgs.length; i++) {
    const img = imgs[i];
    if (img.hasAttribute("src")) {
      img.removeAttribute("src");
    }
  }
  const canvases = root.querySelectorAll("canvas");
  for (let i = 0; i < canvases.length; i++) {
    const c = canvases[i];
    if (c.width || c.height) {
      c.width = 0;
      c.height = 0;
    }
  }
}

export function debounce(fn, waitMs = 110) {
  let timer = 0;
  return function debounced(...args) {
    clearTimeout(timer);
    timer = setTimeout(() => {
      timer = 0;
      fn.apply(this, args);
    }, waitMs);
  };
}

/**
 * GridRecyclerView — Android RecyclerView (GridLayoutManager) equivalent for the Web DOM.
 *
 * Keeps only [visibleRows + 2 * overscanRows] cards mounted in the DOM regardless of
 * whether the library has 100 or 10,000 entries, recycling ViewHolder slots and explicitly
 * releasing off-screen image/canvas memory.
 */
export class GridRecyclerView {
  constructor(hostEl, options = {}) {
    this.host = hostEl;
    this.scrollTarget = options.scrollTarget || window; // window or an HTMLElement
    this.hostClass = options.hostClass || options.viewportClass || "media-grid";
    this.viewportClass = options.viewportClass || "media-grid";
    this.getMinCardWidth = typeof options.getMinCardWidth === "function"
      ? options.getMinCardWidth
      : () => Number(options.minCardWidth) || 205;
    this.getGap = typeof options.getGap === "function"
      ? options.getGap
      : () => Number(options.gap) || 16;
    this.getFixedColumns = typeof options.getFixedColumns === "function"
      ? options.getFixedColumns
      : () => 0;
    this.estimatedRowHeight = Number(options.estimatedRowHeight) || 390;
    this.overscanRows = Math.max(1, Number(options.overscanRows) || 2);
    this.maxPoolSize = Math.max(24, Number(options.maxPoolSize) || 64);
    this.getKey = typeof options.getKey === "function"
      ? options.getKey
      : (item, idx) => String(item?.id ?? idx);
    this.renderItemHtml = options.renderItemHtml;
    this.onItemBound = typeof options.onItemBound === "function" ? options.onItemBound : null;
    this.onItemRecycled = typeof options.onItemRecycled === "function" ? options.onItemRecycled : null;

    this.items = [];
    this.active = false;
    this.columns = 1;
    this.gap = 16;
    this.rowHeight = this.estimatedRowHeight;
    this.measuredHeight = false;
    this.lastRangeKey = "";
    this.rafId = 0;

    // ViewHolder pool & active map: index -> { el, key }
    this.activeSlots = new Map();
    this.pool = [];

    this.stageEl = null;
    this.viewportEl = null;

    this._onScroll = () => this.scheduleUpdate();
    this._onResize = () => {
      this.measuredHeight = false;
      this.lastRangeKey = "";
      this.scheduleUpdate();
    };
    this._ro = null;
  }

  _ensureDom() {
    if (this.stageEl && this.stageEl.parentElement === this.host && this.viewportEl) {
      return;
    }
    this.host.innerHTML = "";
    this.host.className = `${this.hostClass} rv-host`;

    const stage = document.createElement("div");
    stage.className = "rv-stage";

    const vp = document.createElement("div");
    vp.className = `${this.viewportClass} rv-viewport`;

    stage.appendChild(vp);
    this.host.appendChild(stage);
    this.stageEl = stage;
    this.viewportEl = vp;
  }

  _attachListeners() {
    if (this.active) return;
    this.active = true;
    const target = this.scrollTarget;
    target.addEventListener("scroll", this._onScroll, { passive: true });
    window.addEventListener("resize", this._onResize, { passive: true });
    if (typeof ResizeObserver !== "undefined" && !this._ro) {
      this._ro = new ResizeObserver(() => {
        if (!this.active) return;
        const nextCols = this._computeColumns();
        if (nextCols !== this.columns) {
          this.measuredHeight = false;
          this.lastRangeKey = "";
          this.scheduleUpdate();
        }
      });
      this._ro.observe(this.host);
    }
  }

  _detachListeners() {
    if (!this.active) return;
    this.active = false;
    this.scrollTarget.removeEventListener("scroll", this._onScroll);
    window.removeEventListener("resize", this._onResize);
    if (this._ro) {
      this._ro.disconnect();
      this._ro = null;
    }
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = 0;
    }
  }

  _computeColumns() {
    const fixed = this.getFixedColumns(window.innerWidth);
    if (fixed > 0) return fixed;
    const w = this.host.clientWidth || (window.innerWidth - 280);
    const minW = Math.max(80, this.getMinCardWidth(w));
    const gap = Math.max(0, this.getGap(w));
    return Math.max(1, Math.floor((w + gap) / (minW + gap)));
  }

  _recycleSlot(slotEl) {
    if (this.onItemRecycled) {
      try { this.onItemRecycled(slotEl); } catch { /* ignore */ }
    }
    releaseElementMedia(slotEl);
    if (slotEl.parentNode) slotEl.parentNode.removeChild(slotEl);
    if (this.pool.length < this.maxPoolSize) {
      slotEl.innerHTML = "";
      slotEl.dataset.rvKey = "";
      this.pool.push(slotEl);
    }
  }

  _acquireSlot() {
    if (this.pool.length > 0) {
      return this.pool.pop();
    }
    const el = document.createElement("div");
    el.className = "rv-slot";
    return el;
  }

  setItems(items, { resetScroll = false, forceRebind = false } = {}) {
    this.items = Array.isArray(items) ? items : [];
    if (!this.items.length) {
      this.pause();
      return;
    }
    this._ensureDom();
    this._attachListeners();
    if (forceRebind) {
      this._evictAll();
      this.measuredHeight = false;
    }
    this.lastRangeKey = "";
    if (resetScroll && this.scrollTarget !== window) {
      this.scrollTarget.scrollTop = 0;
    }
    this.renderNow();
  }

  invalidateMeasurement() {
    this.columns = 0;
    this.measuredHeight = false;
    this.lastRangeKey = "";
    if (this.active && this.items.length) {
      this.scheduleUpdate();
    }
  }

  scheduleUpdate() {
    if (!this.active || this.rafId) return;
    this.rafId = requestAnimationFrame(() => {
      this.rafId = 0;
      if (this.active) this.renderNow();
    });
  }

  _evictAll() {
    for (const entry of this.activeSlots.values()) {
      this._recycleSlot(entry.el);
    }
    this.activeSlots.clear();
  }

  /**
   * Unmounts visible ViewHolders & clears decoded image memory when view becomes hidden.
   */
  pause() {
    this._detachListeners();
    this._evictAll();
    this.pool.length = 0;
    this.lastRangeKey = "";
    if (this.viewportEl) {
      this.viewportEl.innerHTML = "";
    }
  }

  renderNow() {
    if (!this.active || !this.stageEl || !this.viewportEl) return;
    const total = this.items.length;
    if (!total) return;

    const hostW = this.host.clientWidth;
    if (hostW <= 0) return; // hidden tab

    this.gap = Math.max(0, this.getGap(hostW));
    const cols = this._computeColumns();
    if (cols !== this.columns) {
      this.columns = cols;
      this.measuredHeight = false;
    }

    const totalRows = Math.ceil(total / cols);
    const rowStride = Math.max(40, this.rowHeight + this.gap);
    const totalHeight = Math.max(0, totalRows * rowStride - this.gap);
    this.stageEl.style.height = `${totalHeight}px`;

    // Determine visible vertical range relative to stageEl top
    let relTop = 0;
    let vpHeight = 800;
    if (this.scrollTarget === window) {
      const rect = this.stageEl.getBoundingClientRect();
      relTop = -rect.top;
      vpHeight = window.innerHeight || 800;
    } else {
      const st = this.scrollTarget;
      const stageRect = this.stageEl.getBoundingClientRect();
      const scrollRect = st.getBoundingClientRect();
      relTop = scrollRect.top - stageRect.top;
      vpHeight = st.clientHeight || 420;
    }

    const rawStartRow = Math.floor(relTop / rowStride);
    const rawEndRow = Math.ceil((relTop + vpHeight) / rowStride);
    const startRow = Math.max(0, rawStartRow - this.overscanRows);
    const endRow = Math.min(totalRows - 1, rawEndRow + this.overscanRows);

    const startIndex = startRow * cols;
    const endIndex = Math.min(total - 1, (endRow + 1) * cols - 1);
    const rangeKey = `${cols}:${startIndex}:${endIndex}:${total}:${Math.round(this.rowHeight)}`;

    if (rangeKey === this.lastRangeKey && this.activeSlots.size === (endIndex - startIndex + 1)) {
      return;
    }
    this.lastRangeKey = rangeKey;

    // 1. Evict slots outside [startIndex, endIndex]
    for (const [idx, rec] of this.activeSlots.entries()) {
      if (idx < startIndex || idx > endIndex) {
        this._recycleSlot(rec.el);
        this.activeSlots.delete(idx);
      }
    }

    // 2. Position viewport layer cleanly using GPU translate3d
    const offsetY = startRow * rowStride;
    this.viewportEl.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
    this.viewportEl.style.gap = `${this.gap}px`;
    this.viewportEl.style.transform = `translate3d(0, ${offsetY}px, 0)`;

    // 3. Bind/update visible slots in exact DOM order
    const frag = document.createDocumentFragment();
    let anyCreatedOrChanged = false;
    for (let i = startIndex; i <= endIndex; i++) {
      const item = this.items[i];
      const key = this.getKey(item, i);
      let rec = this.activeSlots.get(i);
      if (rec && rec.key === key) {
        frag.appendChild(rec.el);
        continue;
      }
      if (rec) {
        this._recycleSlot(rec.el);
        this.activeSlots.delete(i);
      }
      const slot = this._acquireSlot();
      slot.dataset.rvKey = key;
      slot.innerHTML = this.renderItemHtml(item, i);
      this.activeSlots.set(i, { el: slot, key });
      frag.appendChild(slot);
      anyCreatedOrChanged = true;
      if (this.onItemBound) {
        this.onItemBound(slot, item, i);
      }
    }
    this.viewportEl.appendChild(frag);

    // 4. Measure real rendered row height once for pixel-accurate scrollbar
    if (!this.measuredHeight && this.activeSlots.size > 0) {
      let maxH = 0;
      let sampleCount = 0;
      for (const rec of this.activeSlots.values()) {
        const h = rec.el.getBoundingClientRect().height;
        if (h > maxH) maxH = h;
        if (++sampleCount >= cols * 2) break;
      }
      if (maxH >= 48) {
        this.measuredHeight = true;
        if (Math.abs(maxH - this.rowHeight) > 4) {
          this.rowHeight = Math.round(maxH);
          const newStride = Math.max(40, this.rowHeight + this.gap);
          this.stageEl.style.height = `${Math.max(0, totalRows * newStride - this.gap)}px`;
          this.viewportEl.style.transform = `translate3d(0, ${startRow * newStride}px, 0)`;
          if (anyCreatedOrChanged) {
            this.lastRangeKey = "";
            this.scheduleUpdate();
          }
        }
      }
    }
  }
}

/**
 * TableRecyclerView — Virtualized <tbody> for HLTB table view.
 * Keeps only ~25–35 <tr> nodes mounted with top & bottom spacer rows.
 */
export class TableRecyclerView {
  constructor(hostEl, options = {}) {
    this.host = hostEl;
    this.colgroupHtml = options.colgroupHtml || "";
    this.headerHtml = options.headerHtml || "";
    this.colSpan = Number(options.colSpan) || 8;
    this.rowHeight = Number(options.rowHeight) || 64;
    this.overscan = Math.max(3, Number(options.overscan) || 8);
    this.renderRowHtml = options.renderRowHtml;

    this.items = [];
    this.active = false;
    this.tbody = null;
    this.measured = false;
    this.lastRangeKey = "";
    this.rafId = 0;
    this._ro = null;
    this._lastWidth = 0;

    this._onScroll = () => this.scheduleUpdate();
    this._onResize = () => {
      this.measured = false;
      this.lastRangeKey = "";
      this.scheduleUpdate();
    };
  }

  _ensureDom() {
    if (this.tbody && this.tbody.isConnected && this.host.contains(this.tbody)) return;
    this.host.className = "media-table-wrap";
    this.host.innerHTML = `
      <table class="media-table">
        ${this.colgroupHtml}
        <thead>${this.headerHtml}</thead>
        <tbody class="rv-table-body"></tbody>
      </table>`;
    this.tbody = this.host.querySelector(".rv-table-body");
  }

  _attach() {
    if (this.active) return;
    this.active = true;
    window.addEventListener("scroll", this._onScroll, { passive: true });
    window.addEventListener("resize", this._onResize, { passive: true });
    if (typeof ResizeObserver !== "undefined" && !this._ro) {
      this._ro = new ResizeObserver(() => {
        if (!this.active) return;
        const w = Math.round(this.host.clientWidth || 0);
        if (w > 0 && Math.abs(w - this._lastWidth) > 24) {
          this._lastWidth = w;
          this.measured = false;
          this.lastRangeKey = "";
          this.scheduleUpdate();
        }
      });
      this._ro.observe(this.host);
    }
  }

  _detach() {
    if (!this.active) return;
    this.active = false;
    window.removeEventListener("scroll", this._onScroll);
    window.removeEventListener("resize", this._onResize);
    if (this._ro) {
      this._ro.disconnect();
      this._ro = null;
    }
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = 0;
    }
  }

  setItems(items) {
    this.items = Array.isArray(items) ? items : [];
    if (!this.items.length) {
      this.pause();
      return;
    }
    this._ensureDom();
    this._attach();
    this.lastRangeKey = "";
    this.renderNow();
  }

  pause() {
    this._detach();
    if (this.tbody) {
      releaseElementMedia(this.tbody);
      this.tbody.innerHTML = "";
    }
    this.lastRangeKey = "";
  }

  scheduleUpdate() {
    if (!this.active || this.rafId) return;
    this.rafId = requestAnimationFrame(() => {
      this.rafId = 0;
      if (this.active) this.renderNow();
    });
  }

  renderNow() {
    if (!this.active || !this.tbody || !this.items.length) return;
    if (this.host.clientWidth <= 0) return;

    const total = this.items.length;
    const rect = this.tbody.getBoundingClientRect();
    const relTop = -rect.top;
    const vpHeight = window.innerHeight || 800;

    const startIdx = Math.max(0, Math.floor(relTop / this.rowHeight) - this.overscan);
    const endIdx = Math.min(total - 1, Math.ceil((relTop + vpHeight) / this.rowHeight) + this.overscan);
    const key = `${startIdx}:${endIdx}:${total}:${this.rowHeight}`;
    if (key === this.lastRangeKey) return;
    this.lastRangeKey = key;

    // Release previous rows' image bitmaps before swapping innerHTML
    releaseElementMedia(this.tbody);

    const topPad = startIdx * this.rowHeight;
    const botPad = Math.max(0, (total - 1 - endIdx) * this.rowHeight);

    const parts = [];
    if (topPad > 0) {
      parts.push(`<tr class="rv-spacer-row" aria-hidden="true"><td colspan="${this.colSpan}" style="height:${topPad}px;padding:0;border:none"></td></tr>`);
    }
    for (let i = startIdx; i <= endIdx; i++) {
      parts.push(this.renderRowHtml(this.items[i], i));
    }
    if (botPad > 0) {
      parts.push(`<tr class="rv-spacer-row" aria-hidden="true"><td colspan="${this.colSpan}" style="height:${botPad}px;padding:0;border:none"></td></tr>`);
    }
    this.tbody.innerHTML = parts.join("");

    if (!this.measured) {
      const sampleRow = this.tbody.querySelector("tr[data-open-id]");
      if (sampleRow) {
        const h = sampleRow.getBoundingClientRect().height;
        if (h >= 36) {
          this.measured = true;
          if (Math.abs(h - this.rowHeight) > 4) {
            this.rowHeight = Math.round(h);
            this.lastRangeKey = "";
            this.scheduleUpdate();
          }
        }
      }
    }
  }
}
