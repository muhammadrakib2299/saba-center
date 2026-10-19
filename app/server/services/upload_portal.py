"""Standalone Web Upload Portal for remote account deliveries over WiFi or API.

Allows friends, partners, or operators to open the upload URL directly in any web browser,
drag and drop account files (.zip or .session + .json pairs), add a note for the operator,
and submit them with progress tracking.
"""

from __future__ import annotations

import html
import secrets

from fastapi.responses import HTMLResponse

#: The app's own policy (``main.SecurityHeaders``) with one change: this page's script may run.
#: That policy is ``script-src 'self'``, and this page is one inline script — so in a real
#: browser the form drew and *Deliver* did nothing at all. A nonce per response opens exactly
#: that script and nothing an injected tag could add. ``test_upload_portal_policy`` holds the
#: two policies to each other.
PORTAL_POLICY = (
    "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; font-src 'self' data:; script-src 'self' 'nonce-{nonce}'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


def portal_response(key: str = "") -> HTMLResponse:
    """The portal page, with the policy that lets its own script run."""
    nonce = secrets.token_urlsafe(18)
    return HTMLResponse(
        content=render_upload_portal(key=key, nonce=nonce),
        headers={
            "content-security-policy": PORTAL_POLICY.format(nonce=nonce),
            # The key may be in the address; never let it leave in a Referer.
            "referrer-policy": "no-referrer",
            "cache-control": "no-store",
        },
    )


def render_upload_portal(key: str = "", nonce: str = "") -> str:
    """Return the self-contained HTML page for the browser account upload portal.

    ``key`` pre-fills the field for links made before keys moved to the fragment
    (``/upload#key=…``, which the script reads and the server never sees).
    """
    safe_key = html.escape(key.strip())
    safe_nonce = html.escape(nonce)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>TG Sell Automations - Account Delivery Portal</title>
  <style>
    :root {{
      --bg: #090d16;
      --card-bg: #111827;
      --card-border: #1f293d;
      --accent: #0ea5e9;
      --accent-hover: #38bdf8;
      --accent-glow: rgba(14, 165, 233, 0.2);
      --success: #10b981;
      --success-glow: rgba(16, 185, 129, 0.2);
      --danger: #ef4444;
      --text: #f1f5f9;
      --text-muted: #94a3b8;
      --text-dim: #64748b;
      --input-bg: #0b1120;
      --input-border: #26334d;
      --radius: 12px;
    }}

    * {{
      box-sizing: border-box;
      margin: 0;
      padding: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    }}

    body {{
      background-color: var(--bg);
      color: var(--text);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      padding: 24px 16px;
      line-height: 1.5;
    }}

    .container {{
      width: 100%;
      max-width: 580px;
    }}

    .header {{
      text-align: center;
      margin-bottom: 24px;
    }}

    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 12px;
      border-radius: 9999px;
      background: rgba(14, 165, 233, 0.12);
      border: 1px solid rgba(14, 165, 233, 0.3);
      color: var(--accent);
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 0.05em;
      text-transform: uppercase;
      margin-bottom: 12px;
    }}

    .badge-dot {{
      width: 8px;
      height: 8px;
      background-color: var(--accent);
      border-radius: 50%;
      box-shadow: 0 0 8px var(--accent);
      animation: pulse 2s infinite;
    }}

    @keyframes pulse {{
      0%, 100% {{ opacity: 1; transform: scale(1); }}
      50% {{ opacity: 0.5; transform: scale(0.85); }}
    }}

    h1 {{
      font-size: 24px;
      font-weight: 700;
      color: #fff;
      letter-spacing: -0.02em;
      margin-bottom: 6px;
    }}

    .subtitle {{
      color: var(--text-muted);
      font-size: 14px;
    }}

    .card {{
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: var(--radius);
      padding: 28px;
      box-shadow: 0 10px 30px rgba(0, 0, 0, 0.4);
      position: relative;
      overflow: hidden;
    }}

    .form-group {{
      margin-bottom: 20px;
    }}

    label {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 13px;
      font-weight: 600;
      color: #cbd5e1;
      margin-bottom: 8px;
    }}

    .hint {{
      font-size: 11px;
      font-weight: 400;
      color: var(--text-dim);
    }}

    .input-wrapper {{
      position: relative;
      display: flex;
      align-items: center;
    }}

    input[type="text"],
    input[type="password"],
    textarea {{
      width: 100%;
      background: var(--input-bg);
      border: 1px solid var(--input-border);
      border-radius: 8px;
      padding: 10px 14px;
      color: #fff;
      font-size: 14px;
      outline: none;
      transition: border-color 0.2s, box-shadow 0.2s;
    }}

    input:focus, textarea:focus {{
      border-color: var(--accent);
      box-shadow: 0 0 0 3px var(--accent-glow);
    }}

    textarea {{
      resize: vertical;
      min-height: 64px;
    }}

    .toggle-key-btn {{
      position: absolute;
      right: 10px;
      background: none;
      border: none;
      color: var(--text-dim);
      cursor: pointer;
      font-size: 12px;
      padding: 4px;
    }}

    .toggle-key-btn:hover {{
      color: var(--text-muted);
    }}

    /* Drop Zone */
    .drop-zone {{
      border: 2px dashed var(--input-border);
      border-radius: 10px;
      padding: 28px 16px;
      text-align: center;
      background: rgba(11, 17, 32, 0.6);
      cursor: pointer;
      transition: all 0.2s;
      position: relative;
    }}

    .drop-zone:hover, .drop-zone.dragover {{
      border-color: var(--accent);
      background: rgba(14, 165, 233, 0.05);
    }}

    .drop-icon {{
      width: 44px;
      height: 44px;
      margin: 0 auto 12px;
      color: var(--accent);
      background: rgba(14, 165, 233, 0.1);
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
    }}

    .drop-icon svg {{
      width: 22px;
      height: 22px;
      stroke-width: 2;
    }}

    .drop-title {{
      font-size: 14px;
      font-weight: 600;
      color: #e2e8f0;
      margin-bottom: 4px;
    }}

    .drop-subtitle {{
      font-size: 12px;
      color: var(--text-dim);
      margin-bottom: 12px;
    }}

    .btn-browse {{
      display: inline-block;
      background: #1e293b;
      border: 1px solid #334155;
      color: #e2e8f0;
      font-size: 12px;
      font-weight: 500;
      padding: 6px 14px;
      border-radius: 6px;
      cursor: pointer;
      transition: background 0.15s;
    }}

    .btn-browse:hover {{
      background: #334155;
      color: #fff;
    }}

    /* File preview */
    .file-preview {{
      display: none;
      margin-top: 12px;
      padding: 10px 14px;
      background: #151e2e;
      border: 1px solid #233044;
      border-radius: 8px;
      font-size: 12px;
      align-items: center;
      justify-content: space-between;
    }}

    .file-preview.show {{
      display: flex;
    }}

    .file-info {{
      display: flex;
      align-items: center;
      gap: 10px;
      overflow: hidden;
    }}

    .file-name {{
      color: #f8fafc;
      font-weight: 500;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}

    .file-meta {{
      color: var(--accent);
      font-weight: 600;
      font-size: 11px;
    }}

    .remove-file-btn {{
      background: none;
      border: none;
      color: var(--text-dim);
      cursor: pointer;
      font-size: 16px;
      line-height: 1;
      padding: 2px 6px;
    }}

    .remove-file-btn:hover {{
      color: var(--danger);
    }}

    /* Submit Button */
    .btn-submit {{
      width: 100%;
      background: linear-gradient(135deg, #0ea5e9, #0284c7);
      color: #ffffff;
      border: none;
      border-radius: 8px;
      padding: 12px 16px;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.2s;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      box-shadow: 0 4px 14px rgba(14, 165, 233, 0.3);
    }}

    .btn-submit:hover:not(:disabled) {{
      background: linear-gradient(135deg, #38bdf8, #0ea5e9);
      box-shadow: 0 6px 20px rgba(14, 165, 233, 0.4);
      transform: translateY(-1px);
    }}

    .btn-submit:disabled {{
      opacity: 0.6;
      cursor: not-allowed;
      transform: none;
    }}

    /* Progress bar */
    .progress-box {{
      display: none;
      margin-top: 16px;
    }}

    .progress-box.show {{
      display: block;
    }}

    .progress-bar-bg {{
      height: 8px;
      background: #1e293b;
      border-radius: 4px;
      overflow: hidden;
      margin-bottom: 6px;
    }}

    .progress-bar-fill {{
      height: 100%;
      width: 0%;
      background: linear-gradient(90deg, #0ea5e9, #10b981);
      transition: width 0.15s ease;
    }}

    .progress-status {{
      display: flex;
      justify-content: space-between;
      font-size: 11px;
      color: var(--text-muted);
    }}

    /* Alert / Status Messages */
    .alert {{
      display: none;
      padding: 12px 14px;
      border-radius: 8px;
      font-size: 13px;
      margin-bottom: 18px;
    }}

    .alert.show {{
      display: block;
    }}

    .alert-error {{
      background: rgba(239, 68, 68, 0.1);
      border: 1px solid rgba(239, 68, 68, 0.3);
      color: #fca5a5;
    }}

    /* Success Card */
    .success-panel {{
      display: none;
      text-align: center;
      padding: 16px 0;
    }}

    .success-panel.show {{
      display: block;
    }}

    .success-icon {{
      width: 56px;
      height: 56px;
      background: rgba(16, 185, 129, 0.15);
      border: 2px solid var(--success);
      color: var(--success);
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
      margin: 0 auto 16px;
      box-shadow: 0 0 20px var(--success-glow);
    }}

    .success-icon svg {{
      width: 28px;
      height: 28px;
      stroke-width: 2.5;
    }}

    .success-title {{
      font-size: 18px;
      font-weight: 700;
      color: #fff;
      margin-bottom: 8px;
    }}

    .success-desc {{
      font-size: 13px;
      color: var(--text-muted);
      margin-bottom: 20px;
      line-height: 1.6;
    }}

    .delivery-details {{
      background: #0b1120;
      border: 1px solid #1e293b;
      border-radius: 8px;
      padding: 14px;
      text-align: left;
      font-size: 12px;
      margin-bottom: 20px;
    }}

    .delivery-row {{
      display: flex;
      justify-content: space-between;
      padding: 4px 0;
      border-bottom: 1px solid #162032;
    }}

    .delivery-row:last-child {{
      border-bottom: none;
    }}

    .delivery-label {{
      color: var(--text-dim);
    }}

    .delivery-val {{
      color: #e2e8f0;
      font-weight: 600;
      font-family: monospace;
    }}

    .footer {{
      text-align: center;
      margin-top: 24px;
      font-size: 12px;
      color: var(--text-dim);
    }}
  </style>
</head>
<body>

  <div class="container">
    <div class="header">
      <div class="badge">
        <span class="badge-dot"></span>
        WiFi / API Delivery
      </div>
      <h1>TG Sell Automations</h1>
      <p class="subtitle">Direct account package upload portal for operator review</p>
    </div>

    <div class="card">
      <div id="alertBox" class="alert alert-error"></div>

      <!-- Main Upload Form -->
      <form id="uploadForm">
        <!-- API Key Field -->
        <div class="form-group">
          <label for="apiKey">
            <span>API Key</span>
            <span class="hint">Scope: imports.run</span>
          </label>
          <div class="input-wrapper">
            <input
              type="password"
              id="apiKey"
              name="apiKey"
              value="{safe_key}"
              placeholder="tgs_xxxxxxxxxxxx_..."
              required
              autocomplete="off"
            />
            <button type="button" class="toggle-key-btn" id="toggleKeyBtn" title="Show/Hide Key">Show</button>
          </div>
        </div>

        <!-- Note Field -->
        <div class="form-group">
          <label for="note">
            <span>Note for Operator</span>
            <span class="hint">Will appear on the operator's Imports screen</span>
          </label>
          <textarea
            id="note"
            name="note"
            placeholder="e.g., 50 fresh Bangladesh accounts from Alex, Batch 01"
            rows="2"
            maxlength="200"
          ></textarea>
        </div>

        <!-- File Upload Area -->
        <div class="form-group">
          <label>
            <span>Account Files</span>
            <span class="hint">.zip archive or .session + .json files</span>
          </label>
          <div class="drop-zone" id="dropZone">
            <div class="drop-icon">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor">
                <path stroke-linecap="round" stroke-linejoin="round" d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
              </svg>
            </div>
            <div class="drop-title">Drag & drop your files here</div>
            <div class="drop-subtitle">Support ZIP archive or multiple .session and .json files</div>
            <div style="display:flex; justify-content:center; gap:8px;">
              <button type="button" class="btn-browse" id="btnBrowseZip">Select ZIP Archive</button>
              <button type="button" class="btn-browse" id="btnBrowseMulti">Select Files</button>
            </div>
            <input type="file" id="fileInputZip" accept=".zip" style="display:none;" />
            <input type="file" id="fileInputMulti" accept=".session,.json,.zip" multiple style="display:none;" />
          </div>

          <!-- File chosen preview -->
          <div class="file-preview" id="filePreview">
            <div class="file-info">
              <span id="previewName" class="file-name">accounts.zip</span>
              <span id="previewMeta" class="file-meta">0 KB</span>
            </div>
            <button type="button" class="remove-file-btn" id="removeFileBtn" title="Remove file">&times;</button>
          </div>
        </div>

        <!-- Submit Button -->
        <button type="submit" class="btn-submit" id="btnSubmit">
          <svg style="width:18px;height:18px;" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
          </svg>
          Deliver Accounts to Operator
        </button>

        <!-- Progress Box -->
        <div class="progress-box" id="progressBox">
          <div class="progress-bar-bg">
            <div class="progress-bar-fill" id="progressFill"></div>
          </div>
          <div class="progress-status">
            <span id="progressText">Uploading...</span>
            <span id="progressPercent">0%</span>
          </div>
        </div>
      </form>

      <!-- Success Screen -->
      <div class="success-panel" id="successPanel">
        <div class="success-icon">
          <svg fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" d="M5 13l4 4L19 7" />
          </svg>
        </div>
        <div class="success-title">Delivery Staged Successfully!</div>
        <p class="success-desc">
          Your account package has been received and safely staged. The operator will review your note and click <strong>Accept & Import</strong> on their TG Sell dashboard to begin verification.
        </p>

        <div class="delivery-details">
          <div class="delivery-row">
            <span class="delivery-label">Delivery ID</span>
            <span class="delivery-val" id="resDeliveryId">-</span>
          </div>
          <div class="delivery-row">
            <span class="delivery-label">Files Count</span>
            <span class="delivery-val" id="resFileCount">-</span>
          </div>
          <div class="delivery-row">
            <span class="delivery-label">Pairs Detected</span>
            <span class="delivery-val" id="resPairsCount">-</span>
          </div>
          <div class="delivery-row">
            <span class="delivery-label">Attached Note</span>
            <span class="delivery-val" id="resNote">-</span>
          </div>
        </div>

        <button type="button" class="btn-submit" id="btnReset">Upload Another Batch</button>
      </div>
    </div>

    <div class="footer">
      TG Sell Automations &bull; Local Network &amp; API Ingestion Pipeline
    </div>
  </div>

  <script nonce="{safe_nonce}">
    (function() {{
      const form = document.getElementById("uploadForm");
      const apiKeyInput = document.getElementById("apiKey");
      const noteInput = document.getElementById("note");
      const toggleKeyBtn = document.getElementById("toggleKeyBtn");
      const dropZone = document.getElementById("dropZone");
      const btnBrowseZip = document.getElementById("btnBrowseZip");
      const btnBrowseMulti = document.getElementById("btnBrowseMulti");
      const fileInputZip = document.getElementById("fileInputZip");
      const fileInputMulti = document.getElementById("fileInputMulti");
      const filePreview = document.getElementById("filePreview");
      const previewName = document.getElementById("previewName");
      const previewMeta = document.getElementById("previewMeta");
      const removeFileBtn = document.getElementById("removeFileBtn");
      const btnSubmit = document.getElementById("btnSubmit");
      const progressBox = document.getElementById("progressBox");
      const progressFill = document.getElementById("progressFill");
      const progressText = document.getElementById("progressText");
      const progressPercent = document.getElementById("progressPercent");
      const alertBox = document.getElementById("alertBox");
      const successPanel = document.getElementById("successPanel");
      const btnReset = document.getElementById("btnReset");

      let selectedZip = null;
      let selectedFiles = [];

      // A key in the fragment (/upload#key=…) never reaches a server, a tunnel or a log.
      // Take it, then drop it from the address bar so it is not left in history.
      const fragment = new URLSearchParams(window.location.hash.slice(1));
      if (fragment.get("key")) {{
        apiKeyInput.value = fragment.get("key");
        history.replaceState(null, "", window.location.pathname);
      }}

      // Restore key from localStorage if empty
      if (!apiKeyInput.value.trim()) {{
        const saved = localStorage.getItem("tgsell_api_key");
        if (saved) apiKeyInput.value = saved;
      }}

      // Toggle Key visibility
      toggleKeyBtn.addEventListener("click", () => {{
        if (apiKeyInput.type === "password") {{
          apiKeyInput.type = "text";
          toggleKeyBtn.textContent = "Hide";
        }} else {{
          apiKeyInput.type = "password";
          toggleKeyBtn.textContent = "Show";
        }}
      }});

      function showAlert(msg) {{
        alertBox.textContent = msg;
        alertBox.classList.add("show");
      }}

      function hideAlert() {{
        alertBox.textContent = "";
        alertBox.classList.remove("show");
      }}

      function formatBytes(bytes) {{
        if (bytes < 1024) return bytes + " B";
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
        return (bytes / (1024 * 1024)).toFixed(1) + " MB";
      }}

      function updatePreview() {{
        if (selectedZip) {{
          previewName.textContent = selectedZip.name;
          previewMeta.textContent = "ZIP Archive (" + formatBytes(selectedZip.size) + ")";
          filePreview.classList.add("show");
          dropZone.style.display = "none";
        }} else if (selectedFiles.length > 0) {{
          const sessions = selectedFiles.filter(f => f.name.toLowerCase().endsWith(".session")).length;
          const jsons = selectedFiles.filter(f => f.name.toLowerCase().endsWith(".json")).length;
          const totalSize = selectedFiles.reduce((acc, f) => acc + f.size, 0);
          previewName.textContent = selectedFiles.length + " files (" + sessions + " sessions, " + jsons + " jsons)";
          previewMeta.textContent = formatBytes(totalSize);
          filePreview.classList.add("show");
          dropZone.style.display = "none";
        }} else {{
          filePreview.classList.remove("show");
          dropZone.style.display = "block";
        }}
      }}

      function clearFiles() {{
        selectedZip = null;
        selectedFiles = [];
        fileInputZip.value = "";
        fileInputMulti.value = "";
        updatePreview();
      }}

      removeFileBtn.addEventListener("click", clearFiles);

      btnBrowseZip.addEventListener("click", (e) => {{
        e.stopPropagation();
        fileInputZip.click();
      }});

      btnBrowseMulti.addEventListener("click", (e) => {{
        e.stopPropagation();
        fileInputMulti.click();
      }});

      dropZone.addEventListener("click", () => {{
        fileInputMulti.click();
      }});

      fileInputZip.addEventListener("change", (e) => {{
        if (e.target.files && e.target.files.length > 0) {{
          selectedZip = e.target.files[0];
          selectedFiles = [];
          updatePreview();
        }}
      }});

      fileInputMulti.addEventListener("change", (e) => {{
        if (e.target.files && e.target.files.length > 0) {{
          const files = Array.from(e.target.files);
          if (files.length === 1 && files[0].name.toLowerCase().endsWith(".zip")) {{
            selectedZip = files[0];
            selectedFiles = [];
          }} else {{
            selectedFiles = files;
            selectedZip = null;
          }}
          updatePreview();
        }}
      }});

      // Drag and drop handlers
      ["dragenter", "dragover"].forEach(name => {{
        dropZone.addEventListener(name, (e) => {{
          e.preventDefault();
          e.stopPropagation();
          dropZone.classList.add("dragover");
        }});
      }});

      ["dragleave", "drop"].forEach(name => {{
        dropZone.addEventListener(name, (e) => {{
          e.preventDefault();
          e.stopPropagation();
          dropZone.classList.remove("dragover");
        }});
      }});

      dropZone.addEventListener("drop", (e) => {{
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length > 0) {{
          const files = Array.from(e.dataTransfer.files);
          if (files.length === 1 && files[0].name.toLowerCase().endsWith(".zip")) {{
            selectedZip = files[0];
            selectedFiles = [];
          }} else {{
            selectedFiles = files;
            selectedZip = null;
          }}
          updatePreview();
        }}
      }});

      // Form submit
      form.addEventListener("submit", (e) => {{
        e.preventDefault();
        hideAlert();

        const apiKey = apiKeyInput.value.trim();
        if (!apiKey) {{
          showAlert("Please enter a valid API key provided by the operator.");
          apiKeyInput.focus();
          return;
        }}

        if (!selectedZip && selectedFiles.length === 0) {{
          showAlert("Please select a ZIP file or .session/.json account files to upload.");
          return;
        }}

        localStorage.setItem("tgsell_api_key", apiKey);

        const formData = new FormData();
        if (selectedZip) {{
          formData.append("file", selectedZip);
        }} else {{
          selectedFiles.forEach(f => formData.append("files", f));
        }}

        const noteVal = noteInput.value.trim();
        if (noteVal) {{
          formData.append("note", noteVal);
        }}

        // Prepare UI for upload
        btnSubmit.disabled = true;
        btnSubmit.textContent = "Uploading accounts...";
        progressBox.classList.add("show");
        progressFill.style.width = "0%";
        progressPercent.textContent = "0%";
        progressText.textContent = "Uploading package...";

        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/v1/imports/upload", true);
        xhr.setRequestHeader("X-API-Key", apiKey);

        xhr.upload.onprogress = (evt) => {{
          if (evt.lengthComputable) {{
            const pct = Math.round((evt.loaded / evt.total) * 100);
            progressFill.style.width = pct + "%";
            progressPercent.textContent = pct + "%";
            progressText.textContent = "Uploaded " + formatBytes(evt.loaded) + " of " + formatBytes(evt.total);
          }}
        }};

        xhr.onload = () => {{
          btnSubmit.disabled = false;
          btnSubmit.innerHTML = `<svg style="width:18px;height:18px;" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" /></svg> Deliver Accounts to Operator`;

          if (xhr.status >= 200 && xhr.status < 300) {{
            let res = {{}};
            try {{
              res = JSON.parse(xhr.responseText);
            }} catch(err) {{}}

            form.style.display = "none";
            document.getElementById("resDeliveryId").textContent = res.delivery_id || res.id || "Staged";
            document.getElementById("resFileCount").textContent = res.file_count || selectedFiles.length || "1 archive";
            document.getElementById("resPairsCount").textContent = res.pairs_count !== undefined ? res.pairs_count + " pairs" : "Auto";
            document.getElementById("resNote").textContent = res.note || noteVal || "(None)";
            successPanel.classList.add("show");
          }} else {{
            progressBox.classList.remove("show");
            let errText = "Upload failed with HTTP " + xhr.status;
            try {{
              const errJson = JSON.parse(xhr.responseText);
              errText = errJson.detail || errJson.title || errText;
            }} catch(err) {{
              if (xhr.responseText) errText = xhr.responseText.slice(0, 150);
            }}
            showAlert(errText);
          }}
        }};

        xhr.onerror = () => {{
          btnSubmit.disabled = false;
          btnSubmit.innerHTML = `<svg style="width:18px;height:18px;" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" /></svg> Deliver Accounts to Operator`;
          progressBox.classList.remove("show");
          showAlert("Connection error: Unable to reach the server. Ensure you are on the same WiFi network and the server is running.");
        }};

        xhr.send(formData);
      }});

      btnReset.addEventListener("click", () => {{
        clearFiles();
        noteInput.value = "";
        hideAlert();
        progressBox.classList.remove("show");
        successPanel.classList.remove("show");
        form.style.display = "block";
      }});
    }})();
  </script>
</body>
</html>
"""
