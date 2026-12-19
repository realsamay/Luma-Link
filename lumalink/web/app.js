"use strict";
const $ = (id) => document.getElementById(id);
let state = null,
  previewSocket = null,
  mirrored = false,
  pollBusy = false,
  noticeTimer;
let pairingURL = "";
function notify(text) {
  $("notice").textContent = text;
  $("notice").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => ($("notice").hidden = true), 7000);
}
async function api(path, body) {
  const response = await fetch(
    path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
async function command(body) {
  try {
    render(await api("/api/control", body));
  } catch (error) {
    notify(error.message);
  }
}
const configure = (settings) => command({ action: "configure", settings });
function metric(id, value, unit) {
  $(id).replaceChildren(document.createTextNode(value));
  const small = document.createElement("small");
  small.textContent = " " + unit;
  $(id).append(small);
}
function render(next) {
  state = next;
  mirrored = next.mirror;
  $("video").classList.toggle("mirrored", mirrored);
  $("mirrorButton").setAttribute("aria-pressed", String(mirrored));
  const live =
    next.connected &&
    next.settings.streaming &&
    next.frameAge !== null &&
    next.frameAge < 2500;
  $("connectionBadge").classList.toggle("connected", next.connected);
  $("connectionBadge").lastElementChild.textContent = next.connected
    ? "iPhone connected"
    : "Waiting for iPhone";
  $("cameraControls").disabled = !next.connected || next.pending;
  $("deviceLabel").textContent = next.connected
    ? next.device.name || "IPHONE CONNECTING"
    : "NO CAMERA CONNECTED";
  $("controlStatus").textContent = next.pending
    ? "Applying camera settings…"
    : next.connected
      ? "Controlled from your laptop"
      : "Ready when you are";
  $("formatLabel").textContent =
    next.settings.resolution.toUpperCase() + " / " + next.settings.fps;
  $("liveDot").classList.toggle("live", live);
  $("previewLabel").textContent = live
    ? "LIVE"
    : next.connected
      ? "WAITING FOR FRAMES"
      : "PREVIEW";
  $("video").hidden = !live;
  $("emptyState").hidden = live;
  $("emptyState").querySelector("h2").innerHTML = next.connected
    ? next.settings.streaming
      ? "Your iPhone is connected.<br>Waiting for the picture."
      : "A moment of privacy.<br>Your camera is paused."
    : "Your best camera.<br>Now on your Linux.";
  $("emptyState").querySelector("p").textContent = next.connected
    ? "Keep Luma Link open on your iPhone."
    : "Pair your iPhone to bring a fresh perspective to your everyday calls.";
  $("connectButton").hidden = next.connected;
  $("pauseButton").textContent = next.settings.streaming
    ? "Ⅱ  Pause camera"
    : "▷  Resume camera";
  $("lensNote").textContent = next.connected
    ? "Only lenses available on your iPhone are enabled."
    : "Available lenses appear after pairing.";
  document.querySelectorAll("[data-lens]").forEach((button) => {
    const lens = (next.device.lenses || []).find(
      (x) => x.id === button.dataset.lens,
    );
    button.disabled = !lens;
    button.classList.toggle(
      "active",
      button.dataset.lens === next.settings.lens,
    );
  });
  document
    .querySelectorAll("[data-fps]")
    .forEach((button) =>
      button.classList.toggle(
        "active",
        Number(button.dataset.fps) === next.settings.fps,
      ),
    );
  for (const id of ["resolution", "quality", "exposure", "torch"]) {
    if (document.activeElement === $(id)) continue;
    if (id === "torch") $(id).checked = next.settings.torch;
    else
      $(id).value =
        id === "quality"
          ? Math.round(next.settings.quality * 100)
          : next.settings[id];
  }
  $("qualityValue").textContent = $("quality").value + "%";
  $("exposureValue").textContent = $("exposure").value + " EV";
  $("torch").disabled = !(next.device.lenses || []).find(
    (x) => x.id === next.settings.lens,
  )?.torch;
  metric("fpsMetric", live ? next.fps : "—", "fps");
  metric("bitrateMetric", live ? next.mbps : "—", "Mbps");
  metric("ageMetric", live ? next.frameAge : "—", "ms");
  $("virtualButton").textContent = next.virtualCamera
    ? "Disable webcam"
    : "Enable webcam ↗";
  $("outputDescription").textContent = next.virtualCamera
    ? "Luma Link is available to your apps · 1080p / 30 fps"
    : "Send your iPhone camera to OBS, Zoom, and more.";
  if (next.error && $("notice").textContent !== next.error) notify(next.error);
  if (next.connected && !previewSocket) openPreview();
  if (!next.connected && previewSocket) {
    previewSocket.close();
    previewSocket = null;
  }
}
function openPreview() {
  const ws = new WebSocket(`ws://${location.host}/preview`);
  previewSocket = ws;
  ws.binaryType = "blob";
  ws.onmessage = (event) => {
    const url = URL.createObjectURL(event.data);
    $("video").onload = () => {
      URL.revokeObjectURL(url);
      if (ws.readyState === WebSocket.OPEN) ws.send("ack");
    };
    $("video").onerror = () => {
      URL.revokeObjectURL(url);
      ws.close();
    };
    $("video").src = url;
  };
  ws.onclose = () => {
    if (previewSocket === ws) previewSocket = null;
  };
}
async function refresh() {
  if (pollBusy) return;
  pollBusy = true;
  try {
    render(await api("/api/state"));
  } catch {
    $("connectionBadge").lastElementChild.textContent = "Console disconnected";
    $("cameraControls").disabled = true;
    $("video").hidden = true;
  } finally {
    pollBusy = false;
  }
}
async function pair() {
  try {
    pairingURL = (await api("/api/pairing")).url;
    $("pairQr").src = "/api/qr?t=" + Date.now();
    $("pairAddress").textContent = state
      ? `${state.host} : ${state.phonePort}`
      : "Local Wi‑Fi connection";
    if (!$("pairDialog").open) $("pairDialog").showModal();
  } catch (error) {
    notify(error.message);
  }
}
for (const id of ["pairButton", "connectButton", "pairNav"])
  $(id).onclick = pair;
$("helpNav").onclick = () => $("helpDialog").showModal();
$("studioNav").onclick = () => window.scrollTo({ top: 0, behavior: "smooth" });
$("copyPair").onclick = async () => {
  try {
    await navigator.clipboard.writeText(pairingURL);
    notify("Pairing link copied. Open it on your iPhone.");
  } catch {
    notify("Clipboard unavailable. Scan the QR code instead.");
  }
};
$("unpairButton").onclick = async () => {
  await command({ action: "disconnect" });
  await pair();
};
$("virtualButton").onclick = () =>
  command({ action: "virtual", enabled: !state?.virtualCamera });
$("pauseButton").onclick = () =>
  configure({ streaming: !state.settings.streaming });
$("resolution").onchange = (event) =>
  configure({ resolution: event.target.value });
$("quality").oninput = (event) =>
  ($("qualityValue").textContent = event.target.value + "%");
$("quality").onchange = (event) =>
  configure({ quality: Number(event.target.value) / 100 });
$("exposure").oninput = (event) =>
  ($("exposureValue").textContent = event.target.value + " EV");
$("exposure").onchange = (event) =>
  configure({ exposure: Number(event.target.value) });
$("torch").onchange = (event) => configure({ torch: event.target.checked });
for (const button of document.querySelectorAll("[data-lens]"))
  button.onclick = () => configure({ lens: button.dataset.lens, torch: false });
for (const button of document.querySelectorAll("[data-fps]"))
  button.onclick = () => configure({ fps: Number(button.dataset.fps) });
$("gridButton").onclick = () => {
  $("grid").hidden = !$("grid").hidden;
  $("gridButton").setAttribute("aria-pressed", String(!$("grid").hidden));
};
$("mirrorButton").onclick = async () => {
  mirrored = !mirrored;
  $("video").classList.toggle("mirrored", mirrored);
  $("mirrorButton").setAttribute("aria-pressed", String(mirrored));
  await command({ action: "mirror", enabled: mirrored });
};
$("fullscreenButton").onclick = async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await $("preview").requestFullscreen();
  } catch {
    notify("Fullscreen is unavailable in this window.");
  }
};
for (const dialog of document.querySelectorAll("dialog"))
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) {
      const r = dialog.getBoundingClientRect();
      if (
        event.clientX < r.left ||
        event.clientX > r.right ||
        event.clientY < r.top ||
        event.clientY > r.bottom
      )
        dialog.close();
    }
  });
refresh();
setInterval(refresh, 1000);
