const API_BASE_URL = "http://127.0.0.1:8000";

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
const platformChips = document.querySelectorAll(".platform-chip");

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

function showError(message) {
  errorBannerEl.textContent = message;
  errorBannerEl.classList.remove("hidden");
}

function clearError() {
  errorBannerEl.textContent = "";
  errorBannerEl.classList.add("hidden");
}

function highlightPlatformChip(platform) {
  platformChips.forEach((chip) => {
    chip.classList.toggle("active", chip.dataset.platform === platform);
  });
}

function clearResult() {
  resultCardEl.classList.add("hidden");
  resultThumbWrapEl.classList.add("hidden");
  resultThumbEl.removeAttribute("src");
  resultNoteEl.classList.add("hidden");
  resultNoteEl.textContent = "";
  highlightPlatformChip(null);
}

function renderResult(data) {
  highlightPlatformChip(data.platform);
  resultPlatformEl.textContent = data.platform;
  resultSourceEl.textContent =
    data.source === "oembed" ? "Official oEmbed Preview" : "Platform Verified";

  const safeThumb = toSafeHttpUrl(data.thumbnail_url);
  if (safeThumb) {
    resultThumbEl.src = safeThumb;
    resultThumbWrapEl.classList.remove("hidden");
  } else {
    resultThumbEl.removeAttribute("src");
    resultThumbWrapEl.classList.add("hidden");
  }

  resultTitleEl.textContent =
    data.title || `${data.platform.toUpperCase()} media link verified`;

  if (data.author_name) {
    resultAuthorEl.textContent = `Creator: ${data.author_name}`;
    resultAuthorEl.classList.remove("hidden");
  } else {
    resultAuthorEl.textContent = "";
    resultAuthorEl.classList.add("hidden");
  }

  const safeNormalizedUrl = toSafeHttpUrl(data.normalized_url);
  if (safeNormalizedUrl) {
    resultUrlEl.href = safeNormalizedUrl;
    resultUrlEl.textContent = safeNormalizedUrl;
    resultUrlEl.classList.remove("hidden");
  } else {
    resultUrlEl.removeAttribute("href");
    resultUrlEl.textContent = "";
    resultUrlEl.classList.add("hidden");
  }

  resultOutputsEl.replaceChildren();
  (data.supported_outputs || []).forEach((item) => {
    const tag = document.createElement("span");
    tag.className = "output-tag";
    tag.textContent = OUTPUT_LABELS[item] || item;
    resultOutputsEl.appendChild(tag);
  });

  if (data.note) {
    resultNoteEl.textContent = data.note;
    resultNoteEl.classList.remove("hidden");
  } else {
    resultNoteEl.textContent = "";
    resultNoteEl.classList.add("hidden");
  }

  resultCardEl.classList.remove("hidden");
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
  clearError();
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      urlInputEl.value = text.trim();
      urlInputEl.focus();
    } else {
      showError("Clipboard is empty.");
    }
  } catch {
    showError("Clipboard access was blocked by the browser. Paste with Ctrl + V.");
  }
});

clearBtnEl.addEventListener("click", () => {
  urlInputEl.value = "";
  clearError();
  clearResult();
  urlInputEl.focus();
});

formEl.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();

  const rawUrl = urlInputEl.value.trim();
  if (!rawUrl) {
    clearResult();
    showError("Please paste a supported media URL first.");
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

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      clearResult();
      const message =
        typeof data.detail === "string"
          ? data.detail
          : `Request failed (HTTP ${response.status}).`;
      showError(message);
      return;
    }

    renderResult(data);
  } catch {
    clearResult();
    showError("Could not reach the SaveAnyMedia API on http://127.0.0.1:8000.");
  } finally {
    submitBtnEl.disabled = false;
    submitBtnEl.textContent = "Inspect Link";
  }
});

document.addEventListener("DOMContentLoaded", checkApiHealth);