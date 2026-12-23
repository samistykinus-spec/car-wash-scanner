const form = document.querySelector("#visit-form");
const plateInput = document.querySelector("#plate-input");
const serviceSelect = document.querySelector("#service-select");
const submitButton = document.querySelector("#submit-button");
const formMessage = document.querySelector("#form-message");
const cameraButton = document.querySelector("#camera-button");
const cameraView = document.querySelector("#camera-view");
const cameraVideo = document.querySelector("#camera-video");
const cameraPlaceholder = document.querySelector("#camera-placeholder");
const cameraMessage = document.querySelector("#camera-message");
const cameraTime = document.querySelector("#camera-time");
const scanButton = document.querySelector("#scan-button");
const platePhotoInput = document.querySelector("#plate-photo-input");
const canvas = document.querySelector("#capture-canvas");
const visitsBody = document.querySelector("#visits-body");
const emptyState = document.querySelector("#empty-state");
const searchInput = document.querySelector("#search-input");
const logoutButton = document.querySelector("#logout-button");
const bookingsBody = document.querySelector("#bookings-body");
const bookingsEmptyState = document.querySelector("#bookings-empty-state");
const bookingMessage = document.querySelector("#booking-message");
const visitMessage = document.querySelector("#visit-message");

let visits = [];
let bookings = [];
let cameraStream = null;
let ocrWorker = null;
let csrfToken = "";

function showMessage(message, success = false) {
  formMessage.textContent = message;
  formMessage.classList.toggle("success", success);
}

function normalizedPlate(value) {
  return value.trim().replace(/\s+/g, " ").toUpperCase();
}

function getActiveVisit(plate) {
  return visits.find((visit) => visit.plate === plate && !visit.departureAt);
}

function updateAction() {
  const plate = normalizedPlate(plateInput.value);
  const activeVisit = plate ? getActiveVisit(plate) : null;
  const isDeparture = Boolean(activeVisit);
  submitButton.querySelector("span").textContent = isDeparture ? "Record departure" : "Record arrival";
  submitButton.querySelector("svg").innerHTML = isDeparture
    ? '<path d="M4 10h12m-5-5 5 5-5 5"/>'
    : '<path d="M10 4v12m-6-6h12"/>';
  document.querySelector("#record-title").textContent = isDeparture ? "Log a departure" : "Log an arrival";
  document.querySelector("#record-description").textContent = isDeparture
    ? "This vehicle is on site. Save to record its departure time."
    : "Enter a new plate for arrival, or an active plate to record departure.";
  serviceSelect.disabled = isDeparture;
}

function formatTime(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}

function formatDate(value) {
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" }).format(new Date(value));
}

function formatDateTime(value) {
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

function renderVisits() {
  const query = searchInput.value.trim().toUpperCase();
  const filtered = [...visits]
    .sort((a, b) => (
      Number(Boolean(a.departureAt)) - Number(Boolean(b.departureAt))
      || new Date(b.arrivalAt) - new Date(a.arrivalAt)
    ))
    .filter((visit) => visit.plate.includes(query));

  visitsBody.replaceChildren();
  emptyState.hidden = filtered.length > 0;
  if (filtered.length === 0 && query) {
    emptyState.querySelector("strong").textContent = "No matching visits";
    emptyState.querySelector("span:last-child").textContent = "Try another plate number.";
  } else if (filtered.length === 0) {
    emptyState.querySelector("strong").textContent = "No visits yet";
    emptyState.querySelector("span:last-child").textContent = "New arrivals will appear here after you record a plate.";
  }

  for (const visit of filtered) {
    const row = document.createElement("tr");
    const status = visit.departureAt ? "Completed" : "On site";
    row.innerHTML = `
      <td><span class="vehicle-cell"><span class="vehicle-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m4 14 2-5.5A2.5 2.5 0 0 1 8.4 7h7.2A2.5 2.5 0 0 1 18 8.5l2 5.5M3 14h18v5H3zm3.5 5v2m11-2v2"/></svg></span>${escapeHtml(visit.plate)}</span></td>
      <td>${escapeHtml(visit.service)}</td>
      <td>${formatTime(visit.arrivalAt)} <span class="table-date">${formatDate(visit.arrivalAt)}</span></td>
      <td>${formatTime(visit.departureAt)}</td>
      <td><span class="status-pill ${visit.departureAt ? "completed" : ""}"><span class="caption-dot"></span>${status}</span></td>
      <td>${visit.departureAt ? "—" : `<button class="departure-button" data-manual-departure="${visit.id}" type="button">Mark departure</button>`}</td>
    `;
    visitsBody.append(row);
  }

  const today = new Date().toDateString();
  const todayVisits = visits.filter((visit) => new Date(visit.arrivalAt).toDateString() === today);
  document.querySelector("#vehicles-today").textContent = todayVisits.length;
  document.querySelector("#on-site-now").textContent = visits.filter((visit) => !visit.departureAt).length;
  document.querySelector("#completed-today").textContent = todayVisits.filter((visit) => visit.departureAt).length;
  document.querySelector("#visit-count").textContent = visits.length;
  document.querySelector("#pending-bookings").textContent = bookings.filter((booking) => booking.status === "pending").length;
  document.querySelector("#booking-count").textContent = bookings.length;
}

function renderBookings() {
  bookingsBody.replaceChildren();
  bookingsEmptyState.hidden = bookings.length > 0;
  const statuses = ["pending", "confirmed", "completed", "cancelled"];

  for (const booking of bookings) {
    const row = document.createElement("tr");
    const status = escapeHtml(booking.status);
    const options = statuses.map((option) => (
      `<option value="${option}" ${option === booking.status ? "selected" : ""}>${option[0].toUpperCase()}${option.slice(1)}</option>`
    )).join("");
    row.innerHTML = `
      <td><span class="booking-customer"><span class="booking-reference">${escapeHtml(booking.reference)}</span><strong>${escapeHtml(booking.customerName)}</strong><small>${escapeHtml(booking.phone)}</small>${booking.notes ? `<small class="booking-notes" title="${escapeHtml(booking.notes)}">Note: ${escapeHtml(booking.notes)}</small>` : ""}</span></td>
      <td>${escapeHtml(booking.service)}</td>
      <td>${formatDateTime(booking.appointmentAt)}</td>
      <td>${booking.plate ? escapeHtml(booking.plate) : "—"}</td>
      <td><span class="status-pill ${status}"><span class="caption-dot"></span>${status[0].toUpperCase()}${status.slice(1)}</span></td>
      <td><select class="booking-status-select" aria-label="Status for ${escapeHtml(booking.reference)}">${options}</select><button class="booking-update-button" data-update-booking="${booking.id}" type="button">Save</button></td>
    `;
    bookingsBody.append(row);
  }
}

function escapeHtml(value) {
  return value.replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function cameraErrorMessage(error) {
  if (["NotFoundError", "DevicesNotFoundError"].includes(error.name)) {
    cameraPlaceholder.querySelector("strong").textContent = "No camera found";
    cameraPlaceholder.querySelector("span").textContent = "Use Scan plate to open your device camera or choose a photo.";
    return "No live camera is available here. Scan plate can still open your device camera or photo picker.";
  }
  if (["NotAllowedError", "PermissionDeniedError"].includes(error.name)) {
    return "Camera permission was denied. Allow camera access in your browser settings, or continue with manual plate entry.";
  }
  if (["NotReadableError", "TrackStartError"].includes(error.name)) {
    return "The camera may be in use by another app. Close it and try again, or continue with manual plate entry.";
  }
  if (error.name === "SecurityError") {
    return "Camera access requires HTTPS or localhost. You can continue with manual plate entry.";
  }
  return `Could not start the camera: ${error.message}`;
}

async function toggleCamera() {
  if (cameraStream) {
    cameraStream.getTracks().forEach((track) => track.stop());
    cameraVideo.srcObject = null;
    cameraStream = null;
    cameraView.classList.remove("is-live");
    cameraButton.querySelector("span").textContent = "Enable camera";
    cameraPlaceholder.querySelector("strong").textContent = "Camera preview is off";
    cameraPlaceholder.querySelector("span").textContent = "Enable your device camera to preview this lane.";
    cameraPlaceholder.hidden = false;
    cameraMessage.textContent = "Camera preview is off. Plate entry works for both arrivals and departures.";
    return;
  }

  if (!navigator.mediaDevices?.getUserMedia) {
    cameraMessage.textContent = "Camera access is not available here. Open this page over HTTPS or localhost; manual plate entry still works.";
    return;
  }

  try {
    try {
      cameraStream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: { ideal: "environment" } },
      });
    } catch (error) {
      if (!["NotFoundError", "OverconstrainedError"].includes(error.name)) throw error;
      cameraStream = await navigator.mediaDevices.getUserMedia({ audio: false, video: true });
    }
    cameraVideo.srcObject = cameraStream;
    cameraView.classList.add("is-live");
    cameraButton.querySelector("span").textContent = "Disable camera";
    cameraPlaceholder.querySelector("strong").textContent = "Camera preview is off";
    cameraPlaceholder.querySelector("span").textContent = "Enable your device camera to preview this lane.";
    cameraMessage.textContent = "";
  } catch (error) {
    cameraMessage.textContent = cameraErrorMessage(error);
  }
}

function captureFrame() {
  if (!cameraStream || cameraVideo.videoWidth === 0) return false;
  return drawImageToCanvas(cameraVideo);
}

function drawImageToCanvas(image) {
  const width = image.videoWidth || image.naturalWidth;
  const height = image.videoHeight || image.naturalHeight;
  if (!width || !height) return false;
  const scale = Math.min(1, 1800 / Math.max(width, height));
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const context = canvas.getContext("2d");
  if (!context) return false;
  context.imageSmoothingQuality = "high";
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  return true;
}

async function recognizePlate() {
  if (!window.Tesseract) {
    cameraMessage.textContent = "The on-device plate scanner could not load. Refresh the page or enter the plate manually.";
    return;
  }

  scanButton.disabled = true;
  cameraMessage.textContent = "Preparing the on-device plate scanner…";
  try {
    if (!ocrWorker) {
      ocrWorker = await window.Tesseract.createWorker("eng", 1, {
        workerPath: "/assets/ocr/worker.min.js",
        corePath: "/assets/ocr",
        langPath: "/assets/ocr",
        workerBlobURL: false,
        logger: (status) => {
          if (["loading tesseract core", "loading language traineddata"].includes(status.status)) {
            const progress = Number.isFinite(status.progress) ? ` ${Math.round(status.progress * 100)}%` : "";
            cameraMessage.textContent = `Loading scanner assets${progress}...`;
          }
        },
      });
      await ocrWorker.setParameters({
        tessedit_char_whitelist: "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-",
        tessedit_pageseg_mode: "7",
      });
    }

    cameraMessage.textContent = "Reading the plate…";
    const { data } = await ocrWorker.recognize(canvas);
    const plate = data.text.toUpperCase().replace(/[^A-Z0-9-]/g, "");
    if (plate.length < 2 || plate.length > 12) {
      cameraMessage.textContent = "No clear plate was detected. Move closer, keep the plate in focus, and try again.";
      return;
    }

    plateInput.value = plate;
    updateAction();
    showMessage("");
    cameraMessage.textContent = `Detected ${plate}. Check the plate field before recording.`;
    plateInput.focus();
  } catch (error) {
    cameraMessage.textContent = `Plate scan failed: ${error.message}`;
  } finally {
    scanButton.disabled = false;
  }
}

async function scanPhoto(file) {
  const photoUrl = URL.createObjectURL(file);
  const image = new Image();
  try {
    await new Promise((resolve, reject) => {
      image.onload = resolve;
      image.onerror = () => reject(new Error("Could not read that photo."));
      image.src = photoUrl;
    });
    if (!drawImageToCanvas(image)) {
      throw new Error("Could not prepare that photo for scanning.");
    }
    await recognizePlate();
  } catch (error) {
    cameraMessage.textContent = `Plate scan failed: ${error.message}`;
  } finally {
    URL.revokeObjectURL(photoUrl);
    platePhotoInput.value = "";
  }
}

function startPlateScan() {
  if (cameraStream) {
    if (!captureFrame()) {
      cameraMessage.textContent = "The camera frame is not ready yet. Wait a moment and try again.";
      return;
    }
    recognizePlate();
    return;
  }
  platePhotoInput.click();
}

async function loadWorkspace() {
  submitButton.disabled = true;
  try {
    const sessionResponse = await fetch("/api/session", { cache: "no-store" });
    if (sessionResponse.status === 401) {
      window.location.assign("/login.html");
      return;
    }
    const session = await window.readWashFlowApiResponse(sessionResponse);
    if (!sessionResponse.ok) throw new Error(session.error || "Could not verify admin session.");
    csrfToken = session.csrfToken;
    document.querySelector("#admin-name").textContent = session.username;

    const [visitsResponse, bookingsResponse] = await Promise.all([
      fetch("/api/visits", { cache: "no-store" }),
      fetch("/api/bookings", { cache: "no-store" }),
    ]);
    if (visitsResponse.status === 401 || bookingsResponse.status === 401) {
      window.location.assign("/login.html");
      return;
    }
    const [visitsResult, bookingsResult] = await Promise.all([
      window.readWashFlowApiResponse(visitsResponse),
      window.readWashFlowApiResponse(bookingsResponse),
    ]);
    if (!visitsResponse.ok) throw new Error(visitsResult.error || "Could not load vehicle visits.");
    if (!bookingsResponse.ok) throw new Error(bookingsResult.error || "Could not load appointment requests.");
    visits = visitsResult.visits;
    bookings = bookingsResult.bookings;
    renderBookings();
    renderVisits();
    updateAction();
    submitButton.disabled = false;
  } catch (error) {
    showMessage(error.message);
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const plate = normalizedPlate(plateInput.value);
  if (plate.length < 2) {
    showMessage("Enter a plate with at least two characters.");
    return;
  }

  submitButton.disabled = true;
  showMessage("");
  try {
    const response = await fetch("/api/visits", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify({ plate, service: serviceSelect.value }),
    });
    if (response.status === 401) {
      window.location.assign("/login.html");
      return;
    }
    const result = await window.readWashFlowApiResponse(response);
    if (!response.ok) throw new Error(result.error || "Could not record this visit.");
    visits = result.visits;
    const eventName = result.action === "departure" ? "Departure" : "Arrival";
    renderVisits();
    plateInput.value = "";
    serviceSelect.disabled = false;
    updateAction();
    showMessage(`${eventName} recorded for ${plate}.`, true);
    plateInput.focus();
  } catch (error) {
    showMessage(error.message);
  } finally {
    submitButton.disabled = false;
  }
});

plateInput.addEventListener("input", () => {
  updateAction();
  if (formMessage.textContent) showMessage("");
});
searchInput.addEventListener("input", renderVisits);
cameraButton.addEventListener("click", toggleCamera);
scanButton.addEventListener("click", startPlateScan);
platePhotoInput.addEventListener("change", () => {
  const [file] = platePhotoInput.files || [];
  if (file) scanPhoto(file);
});

visitsBody.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-manual-departure]");
  if (!button) return;
  button.disabled = true;
  visitMessage.textContent = "";

  try {
    const response = await fetch(`/api/visits/${button.dataset.manualDeparture}/departure`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: "{}",
    });
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    const result = await window.readWashFlowApiResponse(response);
    if (!response.ok) {
      if (response.status === 409) {
        const freshResponse = await fetch("/api/visits", { cache: "no-store" });
        if (freshResponse.ok) {
          visits = (await window.readWashFlowApiResponse(freshResponse)).visits;
          renderVisits();
          updateAction();
        }
      }
      throw new Error(result.error || "Could not record this departure.");
    }
    visits = result.visits;
    renderVisits();
    updateAction();
    visitMessage.textContent = `Manual departure recorded for ${result.visit.plate}.`;
  } catch (error) {
    visitMessage.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

bookingsBody.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-update-booking]");
  if (!button) return;
  const row = button.closest("tr");
  button.disabled = true;
  bookingMessage.textContent = "";
  try {
    const response = await fetch(`/api/bookings/${button.dataset.updateBooking}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
      },
      body: JSON.stringify({ status: row.querySelector("select").value }),
    });
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    const result = await window.readWashFlowApiResponse(response);
    if (!response.ok) throw new Error(result.error || "Could not update the booking.");
    bookings = result.bookings;
    renderBookings();
    renderVisits();
    bookingMessage.textContent = "Booking status updated.";
  } catch (error) {
    bookingMessage.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

logoutButton.addEventListener("click", async () => {
  logoutButton.disabled = true;
  try {
    const response = await fetch("/api/logout", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: "{}",
    });
    if (!response.ok) {
      const result = await window.readWashFlowApiResponse(response);
      throw new Error(result.error || "Could not sign out.");
    }
    window.location.assign("/login");
  } catch (error) {
    showMessage(error.message);
    logoutButton.disabled = false;
  }
});

function updateClock() {
  const now = new Date();
  document.querySelector("#today-label").textContent = new Intl.DateTimeFormat(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
  }).format(now);
  document.querySelector("#table-date").textContent = new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(now);
  cameraTime.textContent = new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(now);
}

cameraVideo.addEventListener("loadedmetadata", () => cameraVideo.play().catch((error) => {
  cameraMessage.textContent = `Could not play the camera preview: ${error.message}`;
}));
window.addEventListener("pagehide", () => {
  cameraStream?.getTracks().forEach((track) => track.stop());
  ocrWorker?.terminate();
});

updateClock();
setInterval(updateClock, 1000);
loadWorkspace();
