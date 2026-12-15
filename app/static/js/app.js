(function () {
  let activeCategory = "All";
  let searchQuery = "";
  let currentTool = null;
  let queuedFiles = [];
  let compareFileB = null;
  let ocrLangs = ["eng"];

  function showToast(msg) {
    const t = document.getElementById("toast");
    t.textContent = msg;
    t.classList.add("show");
    setTimeout(() => t.classList.remove("show"), 3500);
  }
  window.showToast = showToast;

  function initTheme() {
    const saved = localStorage.getItem("ap_theme") || "light";
    document.documentElement.setAttribute("data-theme", saved);
    updateThemeBtn(saved);
  }

  function toggleTheme() {
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    const nxt = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", nxt);
    localStorage.setItem("ap_theme", nxt);
    updateThemeBtn(nxt);
  }

  function updateThemeBtn(theme) {
    const btn = document.getElementById("theme-toggle");
    if (btn) btn.textContent = theme === "dark" ? "☀️ Light" : "🌙 Dark";
  }

  async function fetchCapabilities() {
    try {
      const r = await fetch("/api/capabilities");
      if (r.ok) {
        const d = await r.json();
        if (Array.isArray(d.ocr_languages) && d.ocr_languages.length) {
          ocrLangs = d.ocr_languages;
        }
      }
    } catch (_) {}
  }

  function renderCategories() {
    const wrap = document.getElementById("categories-bar");
    const cats = ["All", ...window.AP_CATEGORIES];
    wrap.innerHTML = cats
      .map(
        (c) =>
          `<button class="cat-pill ${c === activeCategory ? "active" : ""}" data-cat="${c}">${c}</button>`
      )
      .join("");
    wrap.querySelectorAll(".cat-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeCategory = btn.getAttribute("data-cat");
        renderCategories();
        renderTools();
      });
    });
  }

  function renderTools() {
    const container = document.getElementById("tools-container");
    const q = searchQuery.trim().toLowerCase();

    const catsToShow =
      activeCategory === "All" ? window.AP_CATEGORIES : [activeCategory];

    let html = "";
    catsToShow.forEach((cat) => {
      const items = window.AP_TOOLS.filter((t) => {
        if (t.category !== cat) return false;
        if (!q) return true;
        return (
          t.title.toLowerCase().includes(q) ||
          t.desc.toLowerCase().includes(q) ||
          t.tag.toLowerCase().includes(q) ||
          t.category.toLowerCase().includes(q)
        );
      });
      if (!items.length) return;
      html += `
        <section class="category-section">
          <h2 class="category-heading">${cat}</h2>
          <div class="tools-grid">
            ${items
              .map(
                (t) => `
              <div class="tool-card" data-tool-id="${t.id}">
                <div class="tool-icon">${t.icon}</div>
                <div class="tool-title">${t.title}</div>
                <div class="tool-desc">${t.desc}</div>
                <span class="tool-tag">${t.tag}</span>
              </div>`
              )
              .join("")}
          </div>
        </section>
      `;
    });

    container.innerHTML =
      html ||
      `<p style="text-align:center;color:var(--text-muted);padding:40px;">No tools matched "${searchQuery}".</p>`;

    container.querySelectorAll(".tool-card").forEach((card) => {
      card.addEventListener("click", () => {
        const tool = window.AP_TOOLS.find(
          (t) => t.id === card.getAttribute("data-tool-id")
        );
        if (tool) openToolModal(tool);
      });
    });
  }

  function openToolModal(tool) {
    currentTool = tool;
    queuedFiles = [];
    compareFileB = null;

    document.getElementById("modal-title").textContent = `${tool.icon} ${tool.title}`;
    document.getElementById("modal-desc").textContent = tool.desc;
    document.getElementById("file-input").accept = tool.accept || "*/*";
    document.getElementById("file-input").multiple = !!tool.multiple;

    const resultBox = document.getElementById("result-box");
    resultBox.classList.remove("active");
    document.getElementById("progress-wrap").classList.remove("active");

    renderFileList();
    renderToolFields(tool);
    document.getElementById("tool-modal-backdrop").classList.add("open");
  }

  function closeToolModal() {
    document.getElementById("tool-modal-backdrop").classList.remove("open");
  }

  function renderFileList() {
    const list = document.getElementById("file-list");
    if (!queuedFiles.length) {
      list.innerHTML = "";
      return;
    }
    list.innerHTML = queuedFiles
      .map(
        (f, idx) => `
      <div class="file-item">
        <span>${idx + 1}. <strong>${f.name}</strong> (${(f.size / 1024).toFixed(1)} KB)</span>
        <div style="display:flex;gap:6px;">
          ${queuedFiles.length > 1 && idx > 0 ? `<button class="btn btn-sm" onclick="window._apMoveFile(${idx}, -1)">↑</button>` : ""}
          ${queuedFiles.length > 1 && idx < queuedFiles.length - 1 ? `<button class="btn btn-sm" onclick="window._apMoveFile(${idx}, 1)">↓</button>` : ""}
          <button class="btn btn-sm btn-danger" onclick="window._apRemoveFile(${idx})">✕</button>
        </div>
      </div>`
      )
      .join("");
  }

  window._apMoveFile = (idx, delta) => {
    const target = idx + delta;
    if (target < 0 || target >= queuedFiles.length) return;
    [queuedFiles[idx], queuedFiles[target]] = [queuedFiles[target], queuedFiles[idx]];
    renderFileList();
  };
  window._apRemoveFile = (idx) => {
    queuedFiles.splice(idx, 1);
    renderFileList();
  };

  function renderToolFields(tool) {
    const wrap = document.getElementById("tool-fields");
    const specialWrap = document.getElementById("tool-special");
    wrap.innerHTML = "";
    specialWrap.innerHTML = "";

    const actionBtn = document.getElementById("run-tool-btn");
    actionBtn.style.display = "inline-flex";
    actionBtn.textContent = tool.specialMode === "editor" ? "Open in Advanced PDF Editor" : "Process & Download";

    if (tool.specialMode === "ocr") {
      actionBtn.style.display = "none";
      specialWrap.innerHTML = `
        <div class="form-grid">
          <div class="field">
            <label>OCR Language (Installed: ${ocrLangs.join(", ")})</label>
            <input id="ocr-lang" type="text" value="eng">
          </div>
          <div class="field">
            <label>Export Format</label>
            <select id="ocr-format">
              <option value="pdf">Searchable PDF</option>
              <option value="txt">Plain Text (.txt)</option>
              <option value="docx">Word Document (.docx)</option>
            </select>
          </div>
        </div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
          <button class="btn btn-primary" id="ocr-scan-btn">1. Run OCR & Review Text</button>
          <button class="btn" id="ocr-export-btn">2. Export Result</button>
        </div>
        <div class="field">
          <label>Extracted Text (Review & Edit Before Exporting)</label>
          <textarea id="ocr-edited-text" rows="7" placeholder="Run OCR to preview and edit recognized text here..."></textarea>
        </div>
      `;
      document.getElementById("ocr-scan-btn").onclick = runOcrPreview;
      document.getElementById("ocr-export-btn").onclick = runOcrExport;
      return;
    }

    if (tool.specialMode === "compare") {
      specialWrap.innerHTML = `
        <div class="field" style="margin-bottom:12px;">
          <label>Second PDF to Compare Against</label>
          <input id="compare-file-b" type="file" accept=".pdf,application/pdf">
        </div>
      `;
      document.getElementById("compare-file-b").addEventListener("change", (e) => {
        compareFileB = e.target.files[0] || null;
      });
    }

    if (tool.specialMode === "sign") {
      specialWrap.innerHTML = `
        <div style="margin-bottom:12px;">
          <label style="display:block;font-size:0.8rem;font-weight:600;color:var(--text-muted);margin-bottom:6px;">Draw Signature Below</label>
          <canvas id="sig-canvas" class="sig-pad" width="420" height="140"></canvas>
          <div style="margin-top:6px;"><button type="button" class="btn btn-sm" id="sig-clear">Clear Signature</button></div>
        </div>
      `;
      initSignaturePad();
    }

    if (!tool.fields || !tool.fields.length) return;
    wrap.innerHTML = `<div class="form-grid">${tool.fields
      .map((f) => {
        if (f.type === "select") {
          return `<div class="field"><label>${f.label}</label><select data-field="${f.name}">${f.options
            .map((o) => `<option value="${o}" ${o === f.default ? "selected" : ""}>${o}</option>`)
            .join("")}</select></div>`;
        }
        if (f.type === "checkbox") {
          return `<div class="field" style="display:flex;align-items:center;gap:8px;padding-top:20px;"><input type="checkbox" style="width:auto;" data-field="${f.name}" ${f.default ? "checked" : ""}><label style="margin:0;">${f.label}</label></div>`;
        }
        if (f.type === "textarea") {
          return `<div class="field" style="grid-column:1/-1;"><label>${f.label}</label><textarea rows="3" data-field="${f.name}">${f.default || ""}</textarea></div>`;
        }
        return `<div class="field"><label>${f.label}</label><input type="${f.type || "text"}" data-field="${f.name}" value="${f.default ?? ""}"></div>`;
      })
      .join("")}</div>`;
  }

  function initSignaturePad() {
    const c = document.getElementById("sig-canvas");
    if (!c) return;
    const ctx = c.getContext("2d");
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 2.5;
    ctx.lineCap = "round";
    let drawing = false;

    const getPos = (e) => {
      const r = c.getBoundingClientRect();
      const pt = e.touches ? e.touches[0] : e;
      return { x: pt.clientX - r.left, y: pt.clientY - r.top };
    };
    const start = (e) => { drawing = true; const p = getPos(e); ctx.beginPath(); ctx.moveTo(p.x, p.y); };
    const move = (e) => { if (!drawing) return; e.preventDefault(); const p = getPos(e); ctx.lineTo(p.x, p.y); ctx.stroke(); };
    const end = () => { drawing = false; };

    c.addEventListener("mousedown", start);
    c.addEventListener("mousemove", move);
    window.addEventListener("mouseup", end);
    c.addEventListener("touchstart", start, { passive: false });
    c.addEventListener("touchmove", move, { passive: false });
    c.addEventListener("touchend", end);

    document.getElementById("sig-clear").onclick = () => ctx.clearRect(0, 0, c.width, c.height);
  }

  async function runOcrPreview() {
    if (!queuedFiles.length) return showToast("Please upload a PDF or image first.");
    const fd = new FormData();
    fd.append("file", queuedFiles[0]);
    fd.append("lang", document.getElementById("ocr-lang").value || "eng");
    setProgress(35, "Running OCR...");
    try {
      const resp = await fetch("/api/ocr/preview", { method: "POST", body: fd });
      if (!resp.ok) throw new Error(await resp.text());
      const data = await resp.json();
      document.getElementById("ocr-edited-text").value = data.full_text;
      setProgress(100, "OCR complete!");
      showToast(`OCR completed using language: ${data.used_lang}`);
    } catch (err) {
      setProgress(0, "");
      showToast("OCR failed: " + err.message);
    }
  }

  async function runOcrExport() {
    if (!queuedFiles.length) return showToast("Please upload a PDF or image first.");
    const fd = new FormData();
    fd.append("file", queuedFiles[0]);
    fd.append("lang", document.getElementById("ocr-lang").value || "eng");
    fd.append("output_format", document.getElementById("ocr-format").value || "pdf");
    const edited = document.getElementById("ocr-edited-text").value;
    if (edited) fd.append("edited_text", edited);
    uploadWithProgress("/api/ocr/export", fd);
  }

  function setProgress(pct, label) {
    const wrap = document.getElementById("progress-wrap");
    const fill = document.getElementById("progress-fill");
    const txt = document.getElementById("progress-label");
    if (pct <= 0) {
      wrap.classList.remove("active");
      return;
    }
    wrap.classList.add("active");
    fill.style.width = `${pct}%`;
    txt.textContent = label || `${pct}%`;
  }

  function uploadWithProgress(url, formData) {
    setProgress(10, "Uploading & processing...");
    document.getElementById("result-box").classList.remove("active");

    const xhr = new XMLHttpRequest();
    xhr.open("POST", url, true);
    xhr.responseType = "blob";

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) {
        const pct = Math.min(75, Math.round((e.loaded / e.total) * 75));
        setProgress(pct, `Uploading (${pct}%)...`);
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        setProgress(100, "Ready!");
        const disp = xhr.getResponseHeader("Content-Disposition") || "";
        const match = disp.match(/filename="?([^"]+)"?/i);
        const filename = match ? match[1] : "output";
        const blobUrl = URL.createObjectURL(xhr.response);

        const dl = document.getElementById("download-link");
        dl.href = blobUrl;
        dl.download = filename;
        document.getElementById("result-filename").textContent = filename;
        document.getElementById("result-box").classList.add("active");
        showToast(`Processed: ${filename}`);
      } else {
        setProgress(0, "");
        const reader = new FileReader();
        reader.onload = () => showToast("Error: " + reader.result);
        reader.readAsText(xhr.response);
      }
    };

    xhr.onerror = () => {
      setProgress(0, "");
      showToast("Network error while processing.");
    };

    xhr.send(formData);
  }

  function runCurrentTool() {
    if (!currentTool) return;
    if (!queuedFiles.length) return showToast("Please select or drop a file first.");

    if (currentTool.specialMode === "editor") {
      closeToolModal();
      window.APEditor.openWithFile(queuedFiles[0]);
      return;
    }

    const fd = new FormData();
    if (currentTool.specialMode === "compare") {
      if (!compareFileB) return showToast("Please select the second PDF to compare.");
      fd.append("file_a", queuedFiles[0]);
      fd.append("file_b", compareFileB);
    } else if (currentTool.multiple) {
      queuedFiles.forEach((f) => fd.append("files", f));
    } else {
      fd.append("file", queuedFiles[0]);
    }

    if (currentTool.fixedParams) {
      Object.entries(currentTool.fixedParams).forEach(([k, v]) => fd.append(k, String(v)));
    }

    if (currentTool.specialMode === "sign") {
      const sigCanvas = document.getElementById("sig-canvas");
      fd.append("signature_data_url", sigCanvas.toDataURL("image/png"));
    }

    document.querySelectorAll("#tool-fields [data-field]").forEach((el) => {
      const name = el.getAttribute("data-field");
      if (el.type === "checkbox") {
        fd.append(name, el.checked ? "true" : "false");
      } else if (el.value !== "") {
        fd.append(name, el.value);
      }
    });

    uploadWithProgress(currentTool.endpoint, fd);
  }

  function bindEvents() {
    initTheme();
    fetchCapabilities();
    renderCategories();
    renderTools();

    document.getElementById("theme-toggle").addEventListener("click", toggleTheme);
    document.getElementById("tool-search").addEventListener("input", (e) => {
      searchQuery = e.target.value;
      renderTools();
    });
    document.getElementById("modal-close").addEventListener("click", closeToolModal);
    document.getElementById("run-tool-btn").addEventListener("click", runCurrentTool);

    document.getElementById("privacy-btn").addEventListener("click", () => {
      document.getElementById("privacy-modal").classList.add("open");
    });
    document.getElementById("privacy-close").addEventListener("click", () => {
      document.getElementById("privacy-modal").classList.remove("open");
    });

    const dz = document.getElementById("dropzone");
    const fi = document.getElementById("file-input");
    dz.addEventListener("click", () => fi.click());
    dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("dragover"); });
    dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      const files = Array.from(e.dataTransfer.files);
      if (!currentTool.multiple) queuedFiles = files.slice(0, 1);
      else queuedFiles = queuedFiles.concat(files);
      renderFileList();
    });
    fi.addEventListener("change", (e) => {
      const files = Array.from(e.target.files);
      if (!currentTool.multiple) queuedFiles = files.slice(0, 1);
      else queuedFiles = queuedFiles.concat(files);
      renderFileList();
      fi.value = "";
    });
  }

  window.addEventListener("DOMContentLoaded", bindEvents);
})();
