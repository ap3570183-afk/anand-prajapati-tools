(function () {
  const state = {
    file: null,
    pages: [], // { page_number, source_page_index, width_pt, height_pt, rotate, preview_url, thumbnail_url, cover_boxes: [], elements: [] }
    currentPageIdx: 0,
    selectedId: null,
    activeTool: "select",
    zoom: 1.15,
    undoStack: [],
    redoStack: [],
    findReplace: [],
    dragging: null,
  };

  const els = {};

  function cacheDom() {
    els.workspace = document.getElementById("editor-workspace");
    els.thumbs = document.getElementById("editor-thumbs");
    els.stage = document.getElementById("editor-stage");
    els.canvas = document.getElementById("editor-canvas");
    els.props = document.getElementById("editor-props");
    els.zoomLabel = document.getElementById("editor-zoom-label");
    els.statusNote = document.getElementById("editor-status-note");
    els.imgInput = document.getElementById("editor-image-input");
  }

  function snapshot() {
    state.undoStack.push(JSON.stringify({ pages: state.pages, currentPageIdx: state.currentPageIdx }));
    if (state.undoStack.length > 40) state.undoStack.shift();
    state.redoStack = [];
  }

  function undo() {
    if (!state.undoStack.length) return;
    state.redoStack.push(JSON.stringify({ pages: state.pages, currentPageIdx: state.currentPageIdx }));
    const prev = JSON.parse(state.undoStack.pop());
    state.pages = prev.pages;
    state.currentPageIdx = Math.min(prev.currentPageIdx, state.pages.length - 1);
    state.selectedId = null;
    renderAll();
  }

  function redo() {
    if (!state.redoStack.length) return;
    state.undoStack.push(JSON.stringify({ pages: state.pages, currentPageIdx: state.currentPageIdx }));
    const nxt = JSON.parse(state.redoStack.pop());
    state.pages = nxt.pages;
    state.currentPageIdx = Math.min(nxt.currentPageIdx, state.pages.length - 1);
    state.selectedId = null;
    renderAll();
  }

  async function openWithFile(file) {
    cacheDom();
    state.file = file;
    state.undoStack = [];
    state.redoStack = [];
    state.findReplace = [];
    state.selectedId = null;
    els.workspace.classList.add("open");
    els.statusNote.textContent = "Inspecting PDF content streams & objects...";

    const fd = new FormData();
    fd.append("file", file);
    fd.append("preview_dpi", "130");

    try {
      const resp = await fetch("/api/editor/inspect", { method: "POST", body: fd });
      if (!resp.ok) throw new Error(await resp.text());
      const data = await resp.json();

      state.pages = data.pages.map((p, idx) => ({
        page_number: p.page_number,
        source_page_index: idx,
        width_pt: p.width_pt,
        height_pt: p.height_pt,
        rotate: 0,
        preview_url: p.preview_url,
        thumbnail_url: p.thumbnail_url,
        cover_boxes: [],
        elements: p.text_elements.map((t) => ({
          id: t.id,
          type: "text",
          isOriginal: true,
          modified: false,
          origBox: { x: t.x, y: t.y, width: t.width, height: t.height },
          x: t.x,
          y: t.y,
          width: t.width,
          height: t.height,
          text: t.text,
          font_family: t.font_family.includes("Times") ? "Times-Roman" : t.font_family.includes("Courier") ? "Courier" : "Helvetica",
          font_size: t.font_size || 11,
          color: t.color || "#0f172a",
          bold: t.font_family.toLowerCase().includes("bold"),
          italic: t.font_family.toLowerCase().includes("italic") || t.font_family.toLowerCase().includes("oblique"),
          underline: false,
          align: "left",
          opacity: 1,
          link: "",
        })),
      }));

      state.currentPageIdx = 0;
      els.statusNote.textContent = data.is_scanned
        ? "Scanned/Image PDF detected: use OCR or overlay text/images."
        : `Loaded ${data.page_count} page(s) with selectable PDF elements.`;
      renderAll();
    } catch (err) {
      window.showToast("Editor inspect failed: " + err.message);
      closeEditor();
    }
  }

  function closeEditor() {
    els.workspace.classList.remove("open");
  }

  function currentPage() {
    return state.pages[state.currentPageIdx];
  }

  function renderAll() {
    renderThumbs();
    renderCanvas();
    renderProps();
    els.zoomLabel.textContent = `${Math.round(state.zoom * 100)}%`;
  }

  function renderThumbs() {
    els.thumbs.innerHTML = "";
    state.pages.forEach((p, idx) => {
      const card = document.createElement("div");
      card.className = "thumb-card" + (idx === state.currentPageIdx ? " active" : "");
      card.innerHTML = `
        ${p.thumbnail_url ? `<img src="${p.thumbnail_url}" alt="Page ${idx + 1}">` : `<div style="height:120px;background:#fff;border-radius:6px;display:flex;align-items:center;justify-content:center;color:#64748b;font-size:12px;">Blank Page</div>`}
        <div style="font-size:12px;font-weight:700;margin-top:6px;">Page ${idx + 1}</div>
      `;
      card.onclick = () => {
        state.currentPageIdx = idx;
        state.selectedId = null;
        renderAll();
      };
      els.thumbs.appendChild(card);
    });
  }

  function renderCanvas() {
    const page = currentPage();
    if (!page) return;
    const w = page.width_pt * state.zoom;
    const h = page.height_pt * state.zoom;
    els.stage.style.width = `${w}px`;
    els.stage.style.height = `${h}px`;
    els.canvas.width = w;
    els.canvas.height = h;

    const ctx = els.canvas.getContext("2d");
    ctx.clearRect(0, 0, w, h);

    const drawOverlay = () => {
      // Cover boxes for modified/deleted original PDF text
      page.cover_boxes.forEach((b) => {
        ctx.fillStyle = b.fill || "#ffffff";
        ctx.fillRect((b.x - 1) * state.zoom, (b.y - 1) * state.zoom, (b.width + 2) * state.zoom, (b.height + 2) * state.zoom);
      });

      page.elements.forEach((el) => {
        // Only draw original text if it was modified (otherwise background PDF preview already shows it)
        if (el.isOriginal && !el.modified) {
          if (el.id === state.selectedId) {
            ctx.save();
            ctx.strokeStyle = "#2563eb";
            ctx.lineWidth = 1.5;
            ctx.setLineDash([4, 3]);
            ctx.strokeRect(el.x * state.zoom, el.y * state.zoom, el.width * state.zoom, el.height * state.zoom);
            ctx.restore();
          }
          return;
        }

        ctx.save();
        ctx.globalAlpha = el.opacity ?? 1;
        if (el.type === "text") {
          const weight = el.bold ? "bold " : "";
          const style = el.italic ? "italic " : "";
          const fam = el.font_family === "Times-Roman" ? "Georgia, serif" : el.font_family === "Courier" ? "monospace" : "Arial, sans-serif";
          ctx.font = `${style}${weight}${el.font_size * state.zoom}px ${fam}`;
          ctx.fillStyle = el.color || "#0f172a";
          ctx.textBaseline = "top";
          const lines = (el.text || "").split("\n");
          lines.forEach((ln, li) => {
            const tx = el.x * state.zoom;
            const ty = (el.y + li * el.font_size * 1.25) * state.zoom;
            ctx.fillText(ln, tx, ty);
            if (el.underline) {
              const tw = ctx.measureText(ln).width;
              ctx.fillRect(tx, ty + el.font_size * state.zoom, tw, 1.5);
            }
          });
        } else if (el.type === "rect") {
          if (el.fill && el.fill !== "transparent") {
            ctx.fillStyle = el.fill;
            ctx.fillRect(el.x * state.zoom, el.y * state.zoom, el.width * state.zoom, el.height * state.zoom);
          }
          ctx.strokeStyle = el.stroke || "#2563eb";
          ctx.lineWidth = (el.stroke_width || 2) * state.zoom;
          ctx.strokeRect(el.x * state.zoom, el.y * state.zoom, el.width * state.zoom, el.height * state.zoom);
        } else if (el.type === "circle") {
          ctx.beginPath();
          ctx.ellipse(
            (el.x + el.width / 2) * state.zoom,
            (el.y + el.height / 2) * state.zoom,
            (el.width / 2) * state.zoom,
            (el.height / 2) * state.zoom,
            0, 0, Math.PI * 2
          );
          if (el.fill && el.fill !== "transparent") {
            ctx.fillStyle = el.fill;
            ctx.fill();
          }
          ctx.strokeStyle = el.stroke || "#2563eb";
          ctx.lineWidth = (el.stroke_width || 2) * state.zoom;
          ctx.stroke();
        } else if (el.type === "line" || el.type === "arrow") {
          const x1 = el.x * state.zoom;
          const y1 = el.y * state.zoom;
          const x2 = (el.x + el.width) * state.zoom;
          const y2 = (el.y + el.height) * state.zoom;
          ctx.strokeStyle = el.stroke || "#2563eb";
          ctx.lineWidth = (el.stroke_width || 2) * state.zoom;
          ctx.beginPath();
          ctx.moveTo(x1, y1);
          ctx.lineTo(x2, y2);
          ctx.stroke();
          if (el.type === "arrow") {
            const ang = Math.atan2(y2 - y1, x2 - x1);
            const hl = 12 * state.zoom;
            ctx.beginPath();
            ctx.moveTo(x2, y2);
            ctx.lineTo(x2 - hl * Math.cos(ang - 0.45), y2 - hl * Math.sin(ang - 0.45));
            ctx.moveTo(x2, y2);
            ctx.lineTo(x2 - hl * Math.cos(ang + 0.45), y2 - hl * Math.sin(ang + 0.45));
            ctx.stroke();
          }
        } else if (el.type === "image" && el._imgObj) {
          ctx.drawImage(el._imgObj, el.x * state.zoom, el.y * state.zoom, el.width * state.zoom, el.height * state.zoom);
        }

        if (el.id === state.selectedId) {
          ctx.strokeStyle = "#2563eb";
          ctx.lineWidth = 1.5;
          ctx.setLineDash([4, 3]);
          ctx.strokeRect(el.x * state.zoom - 2, el.y * state.zoom - 2, el.width * state.zoom + 4, el.height * state.zoom + 4);
        }
        ctx.restore();
      });
    };

    if (page.preview_url) {
      const bg = new Image();
      bg.onload = () => {
        ctx.drawImage(bg, 0, 0, w, h);
        drawOverlay();
      };
      bg.src = page.preview_url;
    } else {
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, w, h);
      drawOverlay();
    }
  }

  function markOriginalModified(page, el) {
    if (el.isOriginal && !el.modified) {
      el.modified = true;
      page.cover_boxes.push({ ...el.origBox, fill: "#ffffff", forId: el.id });
    }
  }

  function renderProps() {
    const page = currentPage();
    const el = page?.elements.find((e) => e.id === state.selectedId);
    if (!el) {
      els.props.innerHTML = `
        <div style="font-weight:700;font-size:0.95rem;">Page & Document Properties</div>
        <div style="font-size:0.82rem;color:var(--text-muted);">Click any text, image, or shape on the canvas to edit its properties, or use the top toolbar to add new elements.</div>
        <div style="display:flex;flex-direction:column;gap:8px;margin-top:8px;">
          <button class="btn btn-sm" onclick="window.APEditor.pageOp('add_blank')">+ Add Blank Page</button>
          <button class="btn btn-sm" onclick="window.APEditor.pageOp('duplicate')">Duplicate Page</button>
          <button class="btn btn-sm" onclick="window.APEditor.pageOp('rotate')">Rotate Page 90°</button>
          <button class="btn btn-sm" onclick="window.APEditor.pageOp('move_up')">Move Page Up</button>
          <button class="btn btn-sm" onclick="window.APEditor.pageOp('move_down')">Move Page Down</button>
          <button class="btn btn-sm btn-danger" onclick="window.APEditor.pageOp('delete')">Delete Page</button>
        </div>
      `;
      return;
    }

    let html = `<div style="font-weight:700;font-size:0.95rem;">Selected: ${el.type.toUpperCase()}</div>`;
    if (el.type === "text") {
      html += `
        <div class="field"><label>Text</label><textarea id="prop-text" rows="3">${el.text || ""}</textarea></div>
        <div class="field"><label>Font Family</label>
          <select id="prop-font">
            <option value="Helvetica" ${el.font_family === "Helvetica" ? "selected" : ""}>Helvetica / Sans</option>
            <option value="Times-Roman" ${el.font_family === "Times-Roman" ? "selected" : ""}>Times / Serif</option>
            <option value="Courier" ${el.font_family === "Courier" ? "selected" : ""}>Courier / Mono</option>
          </select>
        </div>
        <div class="form-grid" style="grid-template-columns:1fr 1fr;gap:8px;margin-bottom:0;">
          <div class="field"><label>Size (pt)</label><input id="prop-size" type="number" value="${el.font_size || 12}"></div>
          <div class="field"><label>Color</label><input id="prop-color" type="color" value="${el.color || "#0f172a"}"></div>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button class="btn btn-sm ${el.bold ? "btn-primary" : ""}" id="prop-bold">B</button>
          <button class="btn btn-sm ${el.italic ? "btn-primary" : ""}" id="prop-italic">I</button>
          <button class="btn btn-sm ${el.underline ? "btn-primary" : ""}" id="prop-underline">U</button>
          <select id="prop-align" style="padding:4px 8px;border-radius:8px;border:1px solid var(--border);background:var(--surface);color:var(--text);">
            <option value="left" ${el.align === "left" ? "selected" : ""}>Left</option>
            <option value="center" ${el.align === "center" ? "selected" : ""}>Center</option>
            <option value="right" ${el.align === "right" ? "selected" : ""}>Right</option>
          </select>
        </div>
        <div class="field"><label>Hyperlink URL (optional)</label><input id="prop-link" type="url" placeholder="https://..." value="${el.link || ""}"></div>
      `;
    } else {
      html += `
        <div class="form-grid" style="grid-template-columns:1fr 1fr;gap:8px;margin-bottom:0;">
          <div class="field"><label>Width</label><input id="prop-w" type="number" value="${Math.round(el.width)}"></div>
          <div class="field"><label>Height</label><input id="prop-h" type="number" value="${Math.round(el.height)}"></div>
          <div class="field"><label>Stroke</label><input id="prop-stroke" type="color" value="${el.stroke || "#2563eb"}"></div>
          <div class="field"><label>Opacity</label><input id="prop-opacity" type="number" step="0.1" min="0.1" max="1" value="${el.opacity ?? 1}"></div>
        </div>
      `;
    }

    html += `
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">
        <button class="btn btn-sm" id="prop-fwd">Bring Forward</button>
        <button class="btn btn-sm" id="prop-back">Send Backward</button>
        <button class="btn btn-sm" id="prop-dup">Duplicate</button>
        <button class="btn btn-sm btn-danger" id="prop-del">Delete</button>
      </div>
    `;
    els.props.innerHTML = html;

    const bind = (id, ev, fn) => {
      const node = document.getElementById(id);
      if (node) node.addEventListener(ev, fn);
    };

    bind("prop-text", "input", (e) => { snapshot(); markOriginalModified(page, el); el.text = e.target.value; renderCanvas(); });
    bind("prop-font", "change", (e) => { snapshot(); markOriginalModified(page, el); el.font_family = e.target.value; renderCanvas(); });
    bind("prop-size", "change", (e) => { snapshot(); markOriginalModified(page, el); el.font_size = Number(e.target.value) || 12; renderCanvas(); });
    bind("prop-color", "input", (e) => { snapshot(); markOriginalModified(page, el); el.color = e.target.value; renderCanvas(); });
    bind("prop-bold", "click", () => { snapshot(); markOriginalModified(page, el); el.bold = !el.bold; renderAll(); });
    bind("prop-italic", "click", () => { snapshot(); markOriginalModified(page, el); el.italic = !el.italic; renderAll(); });
    bind("prop-underline", "click", () => { snapshot(); markOriginalModified(page, el); el.underline = !el.underline; renderAll(); });
    bind("prop-align", "change", (e) => { snapshot(); markOriginalModified(page, el); el.align = e.target.value; renderCanvas(); });
    bind("prop-link", "input", (e) => { markOriginalModified(page, el); el.link = e.target.value; });
    bind("prop-w", "change", (e) => { snapshot(); el.width = Number(e.target.value) || 40; renderCanvas(); });
    bind("prop-h", "change", (e) => { snapshot(); el.height = Number(e.target.value) || 40; renderCanvas(); });
    bind("prop-stroke", "input", (e) => { snapshot(); el.stroke = e.target.value; renderCanvas(); });
    bind("prop-opacity", "change", (e) => { snapshot(); el.opacity = Number(e.target.value) || 1; renderCanvas(); });
    bind("prop-fwd", "click", () => {
      snapshot();
      const idx = page.elements.indexOf(el);
      if (idx < page.elements.length - 1) {
        [page.elements[idx], page.elements[idx + 1]] = [page.elements[idx + 1], page.elements[idx]];
        renderCanvas();
      }
    });
    bind("prop-back", "click", () => {
      snapshot();
      const idx = page.elements.indexOf(el);
      if (idx > 0) {
        [page.elements[idx], page.elements[idx - 1]] = [page.elements[idx - 1], page.elements[idx]];
        renderCanvas();
      }
    });
    bind("prop-dup", "click", () => duplicateSelected());
    bind("prop-del", "click", () => deleteSelected());
  }

  function deleteSelected() {
    const page = currentPage();
    if (!page || !state.selectedId) return;
    snapshot();
    const idx = page.elements.findIndex((e) => e.id === state.selectedId);
    if (idx !== -1) {
      const el = page.elements[idx];
      if (el.isOriginal && !el.modified) {
        page.cover_boxes.push({ ...el.origBox, fill: "#ffffff" });
      }
      page.elements.splice(idx, 1);
      state.selectedId = null;
      renderAll();
    }
  }

  function duplicateSelected() {
    const page = currentPage();
    if (!page || !state.selectedId) return;
    const el = page.elements.find((e) => e.id === state.selectedId);
    if (!el) return;
    snapshot();
    const copy = { ...el, id: "el_" + Date.now(), isOriginal: false, modified: true, x: el.x + 16, y: el.y + 16 };
    page.elements.push(copy);
    state.selectedId = copy.id;
    renderAll();
  }

  function setTool(tool) {
    state.activeTool = tool;
    if (tool === "image") {
      els.imgInput.click();
    }
  }

  function pageOp(op) {
    if (!state.pages.length) return;
    snapshot();
    const idx = state.currentPageIdx;
    if (op === "add_blank") {
      state.pages.splice(idx + 1, 0, {
        page_number: state.pages.length + 1,
        source_page_index: -1,
        width_pt: 595.28,
        height_pt: 841.89,
        rotate: 0,
        preview_url: null,
        thumbnail_url: null,
        cover_boxes: [],
        elements: [],
      });
      state.currentPageIdx = idx + 1;
    } else if (op === "duplicate") {
      const clone = JSON.parse(JSON.stringify(state.pages[idx]));
      state.pages.splice(idx + 1, 0, clone);
      state.currentPageIdx = idx + 1;
    } else if (op === "rotate") {
      state.pages[idx].rotate = (state.pages[idx].rotate + 90) % 360;
      window.showToast("Page rotation queued (+90° on export).");
    } else if (op === "move_up" && idx > 0) {
      [state.pages[idx], state.pages[idx - 1]] = [state.pages[idx - 1], state.pages[idx]];
      state.currentPageIdx = idx - 1;
    } else if (op === "move_down" && idx < state.pages.length - 1) {
      [state.pages[idx], state.pages[idx + 1]] = [state.pages[idx + 1], state.pages[idx]];
      state.currentPageIdx = idx + 1;
    } else if (op === "delete" && state.pages.length > 1) {
      state.pages.splice(idx, 1);
      state.currentPageIdx = Math.max(0, idx - 1);
    }
    renderAll();
  }

  function openFindReplace() {
    const find = prompt("Find exact text in PDF:");
    if (!find) return;
    const replace = prompt(`Replace "${find}" with:`, "") ?? "";
    state.findReplace.push({ find, replace });
    // Also update visible text elements
    state.pages.forEach((p) => {
      p.elements.forEach((el) => {
        if (el.type === "text" && el.text.includes(find)) {
          markOriginalModified(p, el);
          el.text = el.text.split(find).join(replace);
        }
      });
    });
    renderAll();
    window.showToast(`Queued Find & Replace: "${find}" → "${replace}"`);
  }

  async function exportPdf() {
    if (!state.file) return;
    els.statusNote.textContent = "Exporting edited PDF...";
    const spec = {
      find_replace: state.findReplace,
      pages: state.pages.map((p) => ({
        source_page_index: p.source_page_index,
        rotate: p.rotate,
        width_pt: p.width_pt,
        height_pt: p.height_pt,
        cover_boxes: p.cover_boxes,
        elements: p.elements
          .filter((el) => !el.isOriginal || el.modified)
          .map((el) => {
            const clean = { ...el };
            delete clean._imgObj;
            if (clean.type === "line" || clean.type === "arrow") {
              clean.x1 = clean.x;
              clean.y1 = clean.y;
              clean.x2 = clean.x + clean.width;
              clean.y2 = clean.y + clean.height;
            }
            return clean;
          }),
      })),
    };

    const fd = new FormData();
    fd.append("file", state.file);
    fd.append("spec_json", JSON.stringify(spec));

    try {
      const resp = await fetch("/api/editor/apply", { method: "POST", body: fd });
      if (!resp.ok) throw new Error(await resp.text());
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = state.file.name.replace(/\.pdf$/i, "") + "_edited.pdf";
      a.click();
      els.statusNote.textContent = "Edited PDF exported successfully!";
      window.showToast("Edited PDF downloaded!");
    } catch (err) {
      els.statusNote.textContent = "Export failed: " + err.message;
      window.showToast("Export failed: " + err.message);
    }
  }

  function bindCanvasEvents() {
    cacheDom();
    els.canvas.addEventListener("mousedown", (e) => {
      const page = currentPage();
      if (!page) return;
      const rect = els.canvas.getBoundingClientRect();
      const x = (e.clientX - rect.left) / state.zoom;
      const y = (e.clientY - rect.top) / state.zoom;

      if (state.activeTool !== "select" && state.activeTool !== "image") {
        snapshot();
        const id = "el_" + Date.now();
        let newEl = null;
        if (state.activeTool === "text") {
          newEl = { id, type: "text", x, y, width: 160, height: 24, text: "New Text", font_family: "Helvetica", font_size: 14, color: "#0f172a", opacity: 1 };
        } else if (state.activeTool === "rect" || state.activeTool === "circle") {
          newEl = { id, type: state.activeTool, x, y, width: 120, height: 70, stroke: "#2563eb", fill: "transparent", stroke_width: 2, opacity: 1 };
        } else if (state.activeTool === "line" || state.activeTool === "arrow") {
          newEl = { id, type: state.activeTool, x, y, width: 120, height: 0, stroke: "#2563eb", stroke_width: 2, opacity: 1 };
        }
        if (newEl) {
          page.elements.push(newEl);
          state.selectedId = id;
          state.activeTool = "select";
          renderAll();
        }
        return;
      }

      // Hit test top-most element
      let hit = null;
      for (let i = page.elements.length - 1; i >= 0; i--) {
        const el = page.elements[i];
        const pad = 6;
        if (x >= el.x - pad && x <= el.x + el.width + pad && y >= el.y - pad && y <= el.y + Math.max(16, el.height) + pad) {
          hit = el;
          break;
        }
      }
      state.selectedId = hit ? hit.id : null;
      if (hit) {
        state.dragging = { el: hit, startX: x, startY: y, origX: hit.x, origY: hit.y, moved: false };
      }
      renderAll();
    });

    window.addEventListener("mousemove", (e) => {
      if (!state.dragging) return;
      const rect = els.canvas.getBoundingClientRect();
      const x = (e.clientX - rect.left) / state.zoom;
      const y = (e.clientY - rect.top) / state.zoom;
      const dx = x - state.dragging.startX;
      const dy = y - state.dragging.startY;
      if (Math.abs(dx) > 2 || Math.abs(dy) > 2) {
        if (!state.dragging.moved) {
          snapshot();
          markOriginalModified(currentPage(), state.dragging.el);
          state.dragging.moved = true;
        }
        state.dragging.el.x = state.dragging.origX + dx;
        state.dragging.el.y = state.dragging.origY + dy;
        renderCanvas();
      }
    });

    window.addEventListener("mouseup", () => {
      state.dragging = null;
    });

    els.imgInput.addEventListener("change", (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const reader = new FileReader();
      reader.onload = () => {
        const img = new Image();
        img.onload = () => {
          snapshot();
          const page = currentPage();
          const scale = Math.min(200 / img.width, 200 / img.height, 1);
          const el = {
            id: "img_" + Date.now(),
            type: "image",
            x: 60,
            y: 60,
            width: img.width * scale,
            height: img.height * scale,
            data_url: reader.result,
            opacity: 1,
            _imgObj: img,
          };
          page.elements.push(el);
          state.selectedId = el.id;
          state.activeTool = "select";
          renderAll();
        };
        img.src = reader.result;
      };
      reader.readAsDataURL(f);
      e.target.value = "";
    });

    window.addEventListener("keydown", (e) => {
      if (!els.workspace.classList.contains("open")) return;
      if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") { e.preventDefault(); redo(); }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d") { e.preventDefault(); duplicateSelected(); }
      if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); deleteSelected(); }
    });
  }

  window.addEventListener("DOMContentLoaded", bindCanvasEvents);

  window.APEditor = {
    openWithFile,
    closeEditor,
    setTool,
    undo,
    redo,
    zoomIn: () => { state.zoom = Math.min(2.5, state.zoom + 0.15); renderAll(); },
    zoomOut: () => { state.zoom = Math.max(0.5, state.zoom - 0.15); renderAll(); },
    toggleFullscreen: () => {
      if (!document.fullscreenElement) els.workspace.requestFullscreen?.();
      else document.exitFullscreen?.();
    },
    pageOp,
    openFindReplace,
    exportPdf,
  };
})();
