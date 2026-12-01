const API_BASE_URL = "http://127.0.0.1:8000";
const MAX_UPLOAD_BYTES = 100 * 1024 * 1024;

const OUTPUT_LABELS = {
  video: "Video",
  audio_mp3: "Audio (MP3)",
  thumbnail: "Thumbnail",
};

const apiStatusEl = document.getElementById("api-status");
const formEl = document.getElementById("inspect-form");
const urlInputEl = document.getElementById("media-url");
const pasteBtnEl = document.getElementById("paste-btn");
const clearBtnEl = document.getElementById("clear-btn");
const submitBtnEl = document.getElementById("submit-btn");
const errorBannerEl = document.getElementById("error-banner");

const resultCardEl = document.getElementById("result-card");
const resultPlatformEl = document.getElementById("result-platform");
const resultSourceEl = document.getElementById("result-source");
const resultThumbWrapEl = document.getElementById("result-thumb-wrap");
const resultThumbEl = document.getElementById("result-thumb");
const resultTitleEl = document.getElementById("result-title");
const resultAuthorEl = document.getElementById("result-author");
const resultUrlEl = document.getElementById("result-url");
const resultOutputsEl = document.getElementById("result-outputs");
const resultNoteEl = document.getElementById("result-note");
const downloadThumbBtnEl = document.getElementById("download-thumb-btn");
const downloadStatusEl = document.getElementById("download-status");
const platformChips = document.querySelectorAll(".platform-chip");

const directFormEl = document.getElementById("direct-form");
const directUrlEl = document.getElementById("direct-url");
const directAuthEl = document.getElementById("direct-auth");
const directInspectBtnEl = document.getElementById("direct-inspect-btn");
const directErrorEl = document.getElementById("direct-error");
const directResultEl = document.getElementById("direct-result");
const directFilenameEl = document.getElementById("direct-filename");
const directSpecsEl = document.getElementById("direct-specs");
const directFormatEl = document.getElementById("direct-format");
const directQualityGroupEl = document.getElementById("direct-quality-group");
const directQualityEl = document.getElementById("direct-quality");
const directBitrateGroupEl = document.getElementById("direct-bitrate-group");
const directBitrateEl = document.getElementById("direct-bitrate");
const directTimestampGroupEl = document.getElementById("direct-timestamp-group");
const directTimestampEl = document.getElementById("direct-timestamp");
const directDownloadBtnEl = document.getElementById("direct-download-btn");
const directSuccessEl = document.getElementById("direct-success");

const convertFormEl = document.getElementById("convert-form");
const mediaFileEl = document.getElementById("media-file");
const convertModeEl = document.getElementById("convert-mode");
const bitrateGroupEl = document.getElementById("bitrate-group");
const mp3BitrateEl = document.getElementById("mp3-bitrate");
const timestampGroupEl = document.getElementById("timestamp-group");
const thumbTimestampEl = document.getElementById("thumb-timestamp");
const mp4QualityGroupEl = document.getElementById("mp4-quality-group");
const mp4QualityEl = document.getElementById("mp4-quality");
const convertBtnEl = document.getElementById("convert-btn");
const convertErrorEl = document.getElementById("convert-error");
const convertSuccessEl = document.getElementById("convert-success");

let currentMediaUrl = null;
let currentDirectUrl = null;

function toSafeHttpUrl(rawUrl) {
  if (typeof rawUrl !== "string" || !rawUrl.trim()) {
    return null;
  }
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
}

function extractDownloadFilename(dispositionHeader, fallback) {
  if (!dispositionHeader) {
    return fallback;
  }
  const match = dispositionHeader.match(/filename\*?=(?:UTF-8''|"?)([^";]+)/i);
  if (!match || !match[1]) {
    return fallback;
  }
  const cleaned = match[1].replace(/[/\\"]/g, "_").trim();
  return cleaned || fallback;
}

function triggerBlobDownload(blob, filename) {
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return "0 B";
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function showBanner(el, message) {
  el.textContent = message;
  el.classList.remove("hidden");
}

function clearBanner(el) {
  el.textContent = "";
  el.classList.add("hidden");
}

function highlightPlatformChip(platform) {
  platformChips.forEach((chip) => {
    chip.classList.toggle("active", chip.dataset.platform === platform);
  });
}

function clearResult() {
  currentMediaUrl = null;
  resultCardEl.classList.add("hidden");
  resultThumbWrapEl.classList.add("hidden");
  resultThumbEl.removeAttribute("src");
  downloadThumbBtnEl.classList.add("hidden");
  clearBanner(downloadStatusEl);
  clearBanner(resultNoteEl);
  highlightPlatformChip(null);
}

function renderResult(data) {
  currentMediaUrl = data.normalized_url || null;
  highlightPlatformChip(data.platform);
  resultPlatformEl.textContent = data.platform;
  resultSourceEl.textContent =
    data.source === "oembed" ? "Official oEmbed Preview" : "Platform Verified";

  const safeThumb = toSafeHttpUrl(data.thumbnail_url);
  if (safeThumb) {
    resultThumbEl.src = safeThumb;
    resultThumbWrapEl.classList.remove("hidden");
    downloadThumbBtnEl.classList.toggle("hidden", !currentMediaUrl);
  } else {
    resultThumbEl.removeAttribute("src");
    resultThumbWrapEl.classList.add("hidden");
    downloadThumbBtnEl.classList.add("hidden");
  }

  resultTitleEl.textContent =
    data.title || `${data.platform.toUpperCase()} media link verified`;

  if (data.author_name) {
    resultAuthorEl.textContent = `Creator: ${data.author_name}`;
    resultAuthorEl.classList.remove("hidden");
  } else {
    clearBanner(resultAuthorEl);
  }

  const safeNormalizedUrl = toSafeHttpUrl(data.normalized_url);
  if (safeNormalizedUrl) {
    resultUrlEl.href = safeNormalizedUrl;
    resultUrlEl.textContent = safeNormalizedUrl;
    resultUrlEl.classList.remove("hidden");
  } else {
    resultUrlEl.removeAttribute("href");
    clearBanner(resultUrlEl);
  }

  resultOutputsEl.replaceChildren();
  (data.supported_outputs || []).forEach((item) => {
    const tag = document.createElement("span");
    tag.className = "output-tag";
    tag.textContent = OUTPUT_LABELS[item] || item;
    resultOutputsEl.appendChild(tag);
  });

  clearBanner(downloadStatusEl);
  if (data.note) {
    showBanner(resultNoteEl, data.note);
  } else {
    clearBanner(resultNoteEl);
  }

  resultCardEl.classList.remove("hidden");
}

function setSelectOptions(selectEl, items, labelFn, preferredValue) {
  selectEl.replaceChildren();
  items.forEach((value) => {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = labelFn ? labelFn(value) : value;
    if (preferredValue && value === preferredValue) {
      opt.selected = true;
    }
    selectEl.appendChild(opt);
  });
}

function updateDirectOptionFields() {
  const fmt = directFormatEl.value;
  directQualityGroupEl.classList.toggle("hidden", fmt !== "mp4");
  directBitrateGroupEl.classList.toggle("hidden", fmt !== "mp3");
  directTimestampGroupEl.classList.toggle("hidden", fmt !== "thumbnail");
}

function clearDirectResult() {
  currentDirectUrl = null;
  directResultEl.classList.add("hidden");
  clearBanner(directSuccessEl);
}

function renderDirectResult(data) {
  currentDirectUrl = data.normalized_url;
  directFilenameEl.textContent = `Verified Media: ${data.filename_hint}`;

  const specs = [];
  if (data.width && data.height) {
    specs.push(`${data.quality_label || ""} (${data.width}x${data.height})`.trim());
  }
  if (Number.isFinite(data.duration_seconds)) {
    specs.push(`${data.duration_seconds.toFixed(1)}s`);
  }
  specs.push(formatBytes(data.size_bytes));
  directSpecsEl.textContent = specs.join(" · ");

  const formats = [];
  if (data.available_mp4_qualities?.length) {
    formats.push("mp4");
  }
  if (data.available_mp3_bitrates?.length) {
    formats.push("mp3");
  }
  if (data.thumbnail_supported) {
    formats.push("thumbnail");
  }

  const formatLabels = {
    mp4: "Video (MP4)",
    mp3: "Audio (MP3)",
    thumbnail: "Thumbnail (JPEG)",
  };
  setSelectOptions(directFormatEl, formats, (val) => formatLabels[val] || val);

  setSelectOptions(
    directQualityEl,
    data.available_mp4_qualities || [],
    (q) => (q === "original" ? "Original Resolution" : q)
  );
  setSelectOptions(
    directBitrateEl,
    data.available_mp3_bitrates || [],
    (b) => `${b.replace("k", "")} kbps`,
    "192k"
  );

  updateDirectOptionFields();
  directResultEl.classList.remove("hidden");
}

async function parseErrorDetail(response) {
  const data = await response.json().catch(() => ({}));
  if (typeof data.detail === "string") {
    return data.detail;
  }
  return `Request failed (HTTP ${response.status}).`;
}

async function checkApiHealth() {
  try {
    const res = await fetch(`${API_BASE_URL}/health`);
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const data = await res.json();
    const ffmpegOk = data?.media_tools?.ffmpeg && data?.media_tools?.ffprobe;
    apiStatusEl.textContent = ffmpegOk ? "API Online · FFmpeg Ready" : "API Online";
    apiStatusEl.className = "status-pill status-online";
  } catch {
    apiStatusEl.textContent = "API Offline (:8000)";
    apiStatusEl.className = "status-pill status-offline";
  }
}

resultThumbEl.addEventListener("error", () => {
  resultThumbWrapEl.classList.add("hidden");
});

pasteBtnEl.addEventListener("click", async () => {
  clearBanner(errorBannerEl);
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      urlInputEl.value = text.trim();
      urlInputEl.focus();
    } else {
      showBanner(errorBannerEl, "Clipboard is empty.");
    }
  } catch {
    showBanner(errorBannerEl, "Clipboard access was blocked by the browser. Paste with Ctrl + V.");
  }
});

clearBtnEl.addEventListener("click", () => {
  urlInputEl.value = "";
  clearBanner(errorBannerEl);
  clearResult();
  urlInputEl.focus();
});

formEl.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearBanner(errorBannerEl);

  const rawUrl = urlInputEl.value.trim();
  if (!rawUrl) {
    clearResult();
    showBanner(errorBannerEl, "Please paste a supported media URL first.");
    urlInputEl.focus();
    return;
  }

  submitBtnEl.disabled = true;
  submitBtnEl.textContent = "Inspecting...";

  try {
    const response = await fetch(`${API_BASE_URL}/api/v1/media/metadata`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({ url: rawUrl }),
    });

    if (!response.ok) {
      clearResult();
      showBanner(errorBannerEl, await parseErrorDetail(response));
      return;
    }

    const data = await response.json();
    renderResult(data);
  } catch {
    clearResult();
    showBanner(errorBannerEl, "Could not reach the SaveAnyMedia API on http://127.0.0.1:8000.");
  } finally {
    submitBtnEl.disabled = false;
    submitBtnEl.textContent = "Inspect Link";
  }
});

downloadThumbBtnEl.addEventListener("click", async () => {
  if (!currentMediaUrl) {
    return;
  }

  clearBanner(errorBannerEl);
  clearBanner(downloadStatusEl);
  downloadThumbBtnEl.disabled = true;
  downloadThumbBtnEl.textContent = "Downloading...";

  try {
    const response = await fetch(`${API_BASE_URL}/api/v1/media/thumbnail-download`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: currentMediaUrl }),
    });

    if (!response.ok) {
      showBanner(errorBannerEl, await parseErrorDetail(response));
      return;
    }

    const blob = await response.blob();
    const filename = extractDownloadFilename(
      response.headers.get("Content-Disposition"),
      "saveanymedia-thumbnail.jpg"
    );
    triggerBlobDownload(blob, filename);
    showBanner(downloadStatusEl, `Downloaded ${filename}`);
  } catch {
    showBanner(errorBannerEl, "Failed to download thumbnail from API.");
  } finally {
    downloadThumbBtnEl.disabled = false;
    downloadThumbBtnEl.textContent = "Download Thumbnail";
  }
});

directUrlEl.addEventListener("input", () => {
  clearBanner(directErrorEl);
  clearDirectResult();
});

directFormatEl.addEventListener("change", updateDirectOptionFields);

directFormEl.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearBanner(directErrorEl);
  clearDirectResult();

  const rawUrl = directUrlEl.value.trim();
  if (!rawUrl) {
    showBanner(directErrorEl, "Please paste a direct .mp4, .webm, or .mp3 URL first.");
    directUrlEl.focus();
    return;
  }
  if (!directAuthEl.checked) {
    showBanner(directErrorEl, "Please confirm you own or are authorized to process this media URL.");
    return;
  }

  directInspectBtnEl.disabled = true;
  directInspectBtnEl.textContent = "Probing...";

  try {
    const response = await fetch(`${API_BASE_URL}/api/v1/media/direct/inspect`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ url: rawUrl, authorized: true }),
    });

    if (!response.ok) {
      showBanner(directErrorEl, await parseErrorDetail(response));
      return;
    }

    const data = await response.json();
    renderDirectResult(data);
  } catch {
    showBanner(directErrorEl, "Could not reach the SaveAnyMedia API on http://127.0.0.1:8000.");
  } finally {
    directInspectBtnEl.disabled = false;
    directInspectBtnEl.textContent = "Inspect Media";
  }
});

directDownloadBtnEl.addEventListener("click", async () => {
  if (!currentDirectUrl) {
    return;
  }
  clearBanner(directErrorEl);
  clearBanner(directSuccessEl);

  if (!directAuthEl.checked) {
    showBanner(directErrorEl, "Please confirm you own or are authorized to process this media URL.");
    return;
  }

  const fmt = directFormatEl.value;
  const payload = {
    url: currentDirectUrl,
    authorized: true,
    output_format: fmt,
  };

  if (fmt === "mp4") {
    payload.quality = directQualityEl.value || "original";
  } else if (fmt === "mp3") {
    payload.bitrate = directBitrateEl.value || "192k";
  } else {
    const ts = Number.parseFloat(directTimestampEl.value);
    if (!Number.isFinite(ts) || ts < 0) {
      showBanner(directErrorEl, "Enter a valid non-negative timestamp.");
      return;
    }
    payload.timestamp_seconds = ts;
  }

  directDownloadBtnEl.disabled = true;
  directDownloadBtnEl.textContent = "Processing...";

  try {
    const response = await fetch(`${API_BASE_URL}/api/v1/media/direct/download`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      showBanner(directErrorEl, await parseErrorDetail(response));
      return;
    }

    const blob = await response.blob();
    const fallbackName =
      fmt === "mp4" ? "media.mp4" : fmt === "mp3" ? "audio.mp3" : "thumbnail.jpg";
    const filename = extractDownloadFilename(
      response.headers.get("Content-Disposition"),
      fallbackName
    );
    triggerBlobDownload(blob, filename);
    showBanner(directSuccessEl, `Download complete! Saved ${filename}.`);
  } catch {
    showBanner(directErrorEl, "Could not download processed media from API.");
  } finally {
    directDownloadBtnEl.disabled = false;
    directDownloadBtnEl.textContent = "Process & Download";
  }
});

function updateConverterFields() {
  const mode = convertModeEl.value;
  bitrateGroupEl.classList.toggle("hidden", mode !== "mp3");
  timestampGroupEl.classList.toggle("hidden", mode !== "thumbnail");
  mp4QualityGroupEl.classList.toggle("hidden", mode !== "mp4");
}

convertModeEl.addEventListener("change", updateConverterFields);

convertFormEl.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearBanner(convertErrorEl);
  clearBanner(convertSuccessEl);

  const file = mediaFileEl.files?.[0];
  if (!file) {
    showBanner(convertErrorEl, "Please choose a video or audio file first.");
    return;
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    showBanner(convertErrorEl, "File exceeds the 100 MB limit.");
    return;
  }

  const mode = convertModeEl.value;
  const formData = new FormData();
  formData.append("file", file);

  let endpoint = `${API_BASE_URL}/api/v1/media/convert/mp3`;
  let fallbackName = "converted.mp3";

  if (mode === "mp3") {
    formData.append("bitrate", mp3BitrateEl.value);
  } else if (mode === "mp4") {
    formData.append("quality", mp4QualityEl.value);
    endpoint = `${API_BASE_URL}/api/v1/media/convert/mp4`;
    fallbackName = `converted-${mp4QualityEl.value}.mp4`;
  } else {
    const ts = Number.parseFloat(thumbTimestampEl.value);
    if (!Number.isFinite(ts) || ts < 0) {
      showBanner(convertErrorEl, "Enter a valid non-negative timestamp.");
      return;
    }
    formData.append("timestamp_seconds", String(ts));
    endpoint = `${API_BASE_URL}/api/v1/media/convert/thumbnail`;
    fallbackName = "thumbnail.jpg";
  }

  convertBtnEl.disabled = true;
  convertBtnEl.textContent = "Converting...";

  try {
    const response = await fetch(endpoint, {
      method: "POST",
      body: formData,
    });

    if (!response.ok) {
      showBanner(convertErrorEl, await parseErrorDetail(response));
      return;
    }

    const blob = await response.blob();
    const filename = extractDownloadFilename(
      response.headers.get("Content-Disposition"),
      fallbackName
    );
    triggerBlobDownload(blob, filename);
    showBanner(convertSuccessEl, `Conversion complete! Downloaded ${filename}.`);
  } catch {
    showBanner(convertErrorEl, "Could not reach the SaveAnyMedia API on http://127.0.0.1:8000.");
  } finally {
    convertBtnEl.disabled = false;
    convertBtnEl.textContent = "Convert & Download";
  }
});

document.addEventListener("DOMContentLoaded", () => {
  checkApiHealth();
  updateConverterFields();
});