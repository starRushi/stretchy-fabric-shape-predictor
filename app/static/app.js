import * as THREE from "three";
import { OrbitControls } from "/static/vendor/OrbitControls.js";

const $ = (id) => document.getElementById(id);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const state = { model: null, fileName: "", fileBytes: null, preview: null, job: null, timer: null, started: 0 };

// ---------- settings ----------
const fields = ["stretch_x", "stretch_y", "fabric_mode", "margin", "fabric_w", "fabric_h", "fabric_E", "fabric_t",
  "material", "custom_E", "quality", "line_detail", "fabric_gsm", "resin_density", "fabric_B", "hoop_d", "hoop_tension"];
function settings() {
  const s = {};
  for (const f of fields) s[f] = $(f).value;
  s.contact = $("contact").checked;
  s.table = $("table").checked;
  return s;
}
$("fabric_mode").addEventListener("change", () => {
  $("marginRow").hidden = $("fabric_mode").value !== "margin";
  $("sizeRow").hidden = $("fabric_mode").value !== "size";
  $("hoopRow").hidden = $("fabric_mode").value !== "hoop";
  refreshPreview();
});
$("material").addEventListener("change", () => { $("customRow").hidden = $("material").value !== "custom"; });
for (const f of ["margin", "fabric_w", "fabric_h", "hoop_tension", "stretch_x", "stretch_y"]) $(f).addEventListener("change", refreshPreview);
// hoop diameter: typed in inches, cm or mm; the simulation always gets mm (kept in the hidden hoop_d field)
const HOOP_MM = { in: 25.4, cm: 10, mm: 1 };
let hoopUnit = "in";
function syncHoop() {
  const v = parseFloat($("hoop_d_val").value);
  if (v > 0) $("hoop_d").value = v * HOOP_MM[hoopUnit];
}
$("hoop_d_val").addEventListener("change", () => { syncHoop(); refreshPreview(); });
$("hoop_unit").addEventListener("change", () => {
  // keep the same physical size, show it in the new unit
  const mm = parseFloat($("hoop_d").value), u = $("hoop_unit").value;
  hoopUnit = u;
  $("hoop_d_val").value = +(mm / HOOP_MM[u]).toFixed(u === "mm" ? 1 : 2);
});
for (const f of ["up", "units"]) $(f).addEventListener("change", () => state.fileBytes && importFile());

function showError(msg) { $("error").hidden = !msg; $("error").textContent = msg || ""; }

// ---------- import ----------
$("file").addEventListener("change", (e) => e.target.files[0] && loadFile(e.target.files[0]));
const drop = $("drop");
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => {
  e.preventDefault(); drop.classList.remove("over");
  if (e.dataTransfer.files[0]) loadFile(e.dataTransfer.files[0]);
});

async function loadFile(file) {
  state.fileName = file.name;
  state.fileBytes = await file.arrayBuffer();
  $("fileName").textContent = file.name;
  importFile();
}

async function importFile() {
  showError("");
  $("fileName").textContent = `${state.fileName} (reading…)`;
  const q = new URLSearchParams({ up: $("up").value, units: $("units").value, settings: JSON.stringify(settings()) });
  const r = await fetch(`/api/import?${q}`, { method: "POST", body: state.fileBytes });
  const data = await r.json();
  if (!r.ok) { showError(data.error); $("fileName").textContent = state.fileName; $("run").disabled = true; return; }
  state.model = data.model;
  state.preview = data;
  $("fileName").textContent = state.fileName;
  $("run").disabled = false;
  selectTab("pattern");
  drawPattern();
}

async function refreshPreview() {
  if (!state.model) return;
  const r = await fetch("/api/preview", { method: "POST", body: JSON.stringify({ model: state.model, settings: settings() }) });
  if (r.ok) { state.preview = await r.json(); drawPattern(); }
}

// ---------- pattern view ----------
function heightColor(t) {
  // sequential ramp: light sand -> deep orange-brown, matches the print color
  const a = [246, 214, 180], b = [150, 62, 20];
  return `rgb(${a.map((v, i) => Math.round(v + (b[i] - v) * t)).join(",")})`;
}
function niceStep(span) {
  for (const s of [1, 2, 5, 10, 20, 25, 50, 100, 200, 500]) if (span / s <= 6) return s;
  return 1000;
}
function drawPattern() {
  const p = state.preview;
  if (!p) return;
  $("emptyState").hidden = true;
  const cv = $("patternCanvas");
  cv.hidden = false;
  const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  cv.width = W * dpr; cv.height = H * dpr;
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, H);
  const [x0, y0, x1, y1] = p.bounds;
  const pad = 48, sc = Math.min((W - 2 * pad) / (x1 - x0), (H - 2 * pad) / (y1 - y0));
  const ox = (W - sc * (x1 - x0)) / 2, oy = (H - sc * (y1 - y0)) / 2;
  const X = (x) => ox + (x - x0) * sc, Y = (y) => H - (oy + (y - y0) * sc);
  const path = (polys) => {
    g.beginPath();
    for (const poly of polys) for (const ring of poly) {
      ring.forEach(([x, y], i) => (i ? g.lineTo(X(x), Y(y)) : g.moveTo(X(x), Y(y))));
      g.closePath();
    }
  };
  // fabric
  path(p.outline); g.fillStyle = css("--sunk"); g.fill(); g.strokeStyle = css("--rule"); g.lineWidth = 1; g.stroke();
  // height map, clipped to the footprint
  const n = p.grid.n, hmax = Math.max(1e-6, p.info.max_height);
  g.save(); path(p.footprint); g.clip("evenodd");
  const cw = (x1 - x0) / (n - 1), ch = (y1 - y0) / (n - 1);
  for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
    const h = p.grid.h[j][i];
    if (h <= 0) continue;
    g.fillStyle = heightColor(h / hmax);
    const x = x0 + (i - 0.5) * cw, y = y0 + (j - 0.5) * ch;
    g.fillRect(X(x), Y(y + ch), cw * sc + 1, ch * sc + 1);
  }
  g.restore();
  path(p.footprint); g.strokeStyle = css("--print"); g.lineWidth = 1.2; g.stroke();
  // scale bar
  const step = niceStep(x1 - x0);
  g.fillStyle = css("--fg2"); g.strokeStyle = css("--fg2"); g.lineWidth = 2;
  g.beginPath(); g.moveTo(X(x0), H - 18); g.lineTo(X(x0 + step), H - 18); g.stroke();
  g.font = `12px ${css("--mono")}`; g.fillText(`${step} mm`, X(x0 + step) + 8, H - 14);
  const i = p.info;
  $("patternInfo").hidden = false;
  $("patternInfo").innerHTML = `<div class="title">As printed (fabric stretched)</div>
    <dl><dt>Print size</dt><dd>${i.print_width} × ${i.print_depth} mm</dd>
    <dt>Fabric piece</dt><dd>${(x1 - x0).toFixed(1)} × ${(y1 - y0).toFixed(1)} mm</dd>
    <dt>Tallest point</dt><dd>${i.max_height} mm</dd>
    <dt>Resin footprint</dt><dd>${i.footprint_area} mm²</dd></dl>
    <div class="legend"><div class="legend-bar" style="background:linear-gradient(90deg,${heightColor(0)},${heightColor(1)})"></div>
    <div class="legend-ticks"><span>0</span><span>resin height (mm)</span><span>${i.max_height}</span></div></div>
    ${i.max_height > 5 ? '<div class="warn">Taller than 5 mm: the thin-layer model gets less accurate.</div>' : ""}`;
}
window.addEventListener("resize", () => { drawPattern(); resize3d(); });

// ---------- run ----------
$("run").addEventListener("click", async () => {
  showError("");
  const r = await fetch("/api/run", { method: "POST", body: JSON.stringify({ model: state.model, name: state.fileName, settings: settings() }) });
  const data = await r.json();
  if (!r.ok) return showError(data.error);
  state.job = data.job; state.started = Date.now();
  $("run").disabled = true; $("cancel").hidden = false; $("progressWrap").hidden = false;
  poll();
});
$("cancel").addEventListener("click", () => state.job && fetch(`/api/job/${state.job}/cancel`, { method: "POST" }));

async function poll() {
  clearTimeout(state.timer);
  const r = await fetch(`/api/job/${state.job}`);
  const j = await r.json();
  $("progressBar").style.width = `${Math.round(100 * j.progress)}%`;
  $("progressMsg").textContent = j.message;
  const s = Math.round((Date.now() - state.started) / 1000);
  $("elapsed").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  if (j.state === "running") { state.timer = setTimeout(poll, 700); return; }
  $("run").disabled = false; $("cancel").hidden = true;
  if (j.state === "error") { showError(j.message); $("progressWrap").hidden = true; return; }
  if (j.state === "cancelled") { $("progressMsg").textContent = "Cancelled"; return; }
  await showResult(j.summary);
}

// ---------- 3D viewer ----------
let renderer, scene, camera, controls, fabricMesh, printMesh, meshData;
function init3d() {
  if (renderer) return;
  const el = $("three");
  renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(window.devicePixelRatio || 1);
  el.appendChild(renderer.domElement);
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(35, 1, 0.1, 5000);
  camera.up.set(0, 0, 1);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f8c, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.4);
  sun.position.set(-1, -1.5, 2.5);
  camera.add(sun); scene.add(camera);
  const loop = () => { requestAnimationFrame(loop); controls.update(); renderer.render(scene, camera); placeLabels(); };
  loop();
  initMeasure();
}
function resize3d() {
  if (!renderer) return;
  const el = $("three");
  const w = el.clientWidth, h = el.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h, false);
  renderer.domElement.style.width = "100%"; renderer.domElement.style.height = "100%";
  camera.aspect = w / h; camera.updateProjectionMatrix();
}
function geometry(pos, faces) {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setIndex(faces);
  g.computeVertexNormals();
  return g;
}
function fitView() {
  const box = new THREE.Box3().setFromObject(fabricMesh);
  const c = box.getCenter(new THREE.Vector3()), r = box.getSize(new THREE.Vector3()).length() / 2;
  const d = r / Math.sin((camera.fov * Math.PI) / 360) * 1.1;
  camera.position.set(c.x - 0.55 * d, c.y - 0.65 * d, c.z + 0.5 * d);
  camera.near = d / 100; camera.far = d * 10; camera.updateProjectionMatrix();
  controls.target.copy(c); controls.update();
}
let tableMesh, hoopMesh;
function applyPositions() {
  const flat = $("showFlat").checked;
  const free = meshData.fabric_free && $("showFree").checked;
  fabricMesh.geometry.attributes.position.array.set(flat ? meshData.fabric_flat : free ? meshData.fabric_free : meshData.fabric_vertices);
  printMesh.geometry.attributes.position.array.set(flat ? meshData.print_flat : free ? meshData.print_free : meshData.print_vertices);
  if (tableMesh) tableMesh.visible = !flat && !free;
  if (hoopMesh) hoopMesh.visible = !flat && !free;
  for (const m of [fabricMesh, printMesh]) {
    m.geometry.attributes.position.needsUpdate = true;
    m.geometry.computeVertexNormals();
    m.geometry.computeBoundingSphere();
    m.geometry.computeBoundingBox();
  }
  clearMeasure();
  updateDims();
}

// ---------- height dimension + two-point measuring ----------
let labels = [], dimGroup = null, dimLabels = [], lastSummary = null, modelR = 50;
const measure = { on: false, pts: [], group: null, labels: [], text: "" };
const overlayMat = (color) => new THREE.LineBasicMaterial({ color, depthTest: false, transparent: true });
function addLabel(text, pos, cls) {
  const el = document.createElement("div");
  el.className = "dim-label" + (cls ? " " + cls : ""); el.textContent = text;
  $("viewShape").appendChild(el);
  const L = { el, pos }; labels.push(L); return L;
}
function dropLabels(list) { for (const L of list) { L.el.remove(); labels.splice(labels.indexOf(L), 1); } list.length = 0; }
function placeLabels() {
  if (!labels.length) return;
  const el = $("three"), w = el.clientWidth, h = el.clientHeight;
  for (const L of labels) {
    const v = L.pos.clone().project(camera);
    L.el.style.display = v.z > -1 && v.z < 1 ? "" : "none";
    L.el.style.left = `${((v.x + 1) / 2) * w}px`; L.el.style.top = `${((1 - v.y) / 2) * h}px`;
  }
}
const mm = (x) => `${(+x).toFixed(1)} mm`;
function updateDims() {
  if (dimGroup) { scene.remove(dimGroup); dimGroup = null; }
  dropLabels(dimLabels);
  const box = new THREE.Box3().setFromObject(fabricMesh).union(new THREE.Box3().setFromObject(printMesh));
  const size = box.getSize(new THREE.Vector3());
  modelR = size.length() / 2;
  const pad = 0.06 * modelR, tick = 0.03 * modelR;
  const x = box.max.x + pad, y = box.min.y, z0 = box.min.z, z1 = box.max.z;
  // vertical dimension line beside the shape, with end ticks and faint guides back to the shape
  const pts = [x, y, z0, x, y, z1, x - tick, y, z0, x + tick, y, z0, x - tick, y, z1, x + tick, y, z1];
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
  dimGroup = new THREE.Group();
  const line = new THREE.LineSegments(g, overlayMat(css("--fg"))); line.renderOrder = 9;
  const gg = new THREE.BufferGeometry();
  gg.setAttribute("position", new THREE.Float32BufferAttribute([box.max.x - pad, y, z0, x, y, z0, box.max.x - pad, y, z1, x, y, z1], 3));
  const guides = new THREE.LineSegments(gg, overlayMat(css("--fg2"))); guides.material.opacity = 0.35; guides.renderOrder = 9;
  dimGroup.add(line, guides); scene.add(dimGroup);
  dimLabels.push(addLabel(mm(z1 - z0), new THREE.Vector3(x, y, (z0 + z1) / 2)));
  const flat = $("showFlat").checked;
  let html = `<div>${flat ? "Height as printed" : "Overall height"} <b>${mm(z1 - z0)}</b></div>
    <div class="sub">Width ${mm(size.x)} × depth ${mm(size.y)}</div>`;
  const sm = lastSummary;
  if (sm && sm.hoop_d && !flat && !(meshData.fabric_free && $("showFree").checked)) {
    const edge = sm.hoop_z0 + sm.hoop_depth;
    html += `<div class="sub">Peak <b>${mm(Math.max(0, z1 - edge))}</b> above the hoop edge, lowest point <b>${mm(Math.max(0, edge - z0))}</b> below it</div>`;
  }
  html += `<div id="measureText" class="sub">${measure.text}</div>`;
  $("dims").innerHTML = html;
}
function setMeasureText(t) { measure.text = t; const el = $("measureText"); if (el) el.textContent = t; }
function clearMeasure() {
  if (measure.group) { scene.remove(measure.group); measure.group = null; }
  dropLabels(measure.labels); measure.pts = [];
  setMeasureText(measure.on ? "Measure: click the first point on the shape." : "");
}
function addMeasurePoint(p) {
  if (measure.pts.length >= 2) clearMeasure();
  if (!measure.group) { measure.group = new THREE.Group(); scene.add(measure.group); }
  const dot = new THREE.Mesh(new THREE.SphereGeometry(0.012 * modelR, 16, 12),
    new THREE.MeshBasicMaterial({ color: css("--accent"), depthTest: false, transparent: true }));
  dot.position.copy(p); dot.renderOrder = 10; measure.group.add(dot);
  measure.pts.push(p.clone());
  if (measure.pts.length === 1) { setMeasureText("Measure: now click the second point."); return; }
  const [a, b] = measure.pts;
  const g = new THREE.BufferGeometry().setFromPoints([a, b]);
  const line = new THREE.Line(g, overlayMat(css("--accent"))); line.renderOrder = 10; measure.group.add(line);
  const d = a.distanceTo(b), across = Math.hypot(b.x - a.x, b.y - a.y), dz = Math.abs(b.z - a.z);
  measure.labels.push(addLabel(mm(d), a.clone().add(b).multiplyScalar(0.5), "measure"));
  setMeasureText(`Measured ${mm(d)} point to point (straight line): ${mm(across)} across, ${mm(dz)} height difference. Click again to start a new measurement.`);
}
function initMeasure() {
  const dom = renderer.domElement, ray = new THREE.Raycaster();
  let down = null;
  dom.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY]; });
  dom.addEventListener("pointerup", (e) => {
    if (!measure.on || !down || !fabricMesh) return;
    const moved = Math.hypot(e.clientX - down[0], e.clientY - down[1]); down = null;
    if (moved > 4) return;  // that was a drag to rotate the view, not a click
    const r = dom.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, 1 - ((e.clientY - r.top) / r.height) * 2), camera);
    const hit = ray.intersectObjects([printMesh, fabricMesh], false)[0];
    if (hit) addMeasurePoint(hit.point);
  });
  $("measureBtn").addEventListener("click", () => {
    measure.on = !measure.on;
    $("measureBtn").setAttribute("aria-pressed", String(measure.on));
    $("three").classList.toggle("measuring", measure.on);
    clearMeasure();
  });
  window.addEventListener("keydown", (e) => { if (e.key === "Escape" && measure.on) clearMeasure(); });
}
$("showFlat").addEventListener("change", () => { applyPositions(); fitView(); });
$("showFree").addEventListener("change", () => { applyPositions(); fitView(); });
$("resetView").addEventListener("click", fitView);

async function showResult(sm) {
  const r = await fetch(`/api/job/${state.job}/mesh`);
  meshData = await r.json();
  selectTab("shape");
  init3d();
  resize3d();
  scene.background = new THREE.Color(css("--bg"));
  if (fabricMesh) { scene.remove(fabricMesh); scene.remove(printMesh); }
  fabricMesh = new THREE.Mesh(geometry(meshData.fabric_vertices, meshData.fabric_faces),
    new THREE.MeshStandardMaterial({ color: 0xc9ced2, roughness: 0.9, side: THREE.DoubleSide }));
  printMesh = new THREE.Mesh(geometry(meshData.print_vertices, meshData.print_faces),
    new THREE.MeshStandardMaterial({ color: sm.material === "vero" ? 0x1f6f78 : 0xd9682b, roughness: 0.55, side: THREE.DoubleSide,
      flatShading: true }));
  scene.add(fabricMesh, printMesh);
  if (tableMesh) { scene.remove(tableMesh); tableMesh = null; }
  $("showFreeWrap").hidden = !meshData.fabric_free;
  $("showFree").checked = false;
  if (hoopMesh) { scene.remove(hoopMesh); hoopMesh = null; }
  if (sm.hoop_d) {
    // wooden ring: fabric edge at its top face
    const ro = sm.hoop_d / 2 + 4, ri = sm.hoop_d / 2;
    const shape = new THREE.Shape(); shape.absarc(0, 0, ro, 0, Math.PI * 2, false);
    const hole = new THREE.Path(); hole.absarc(0, 0, ri, 0, Math.PI * 2, true); shape.holes.push(hole);
    hoopMesh = new THREE.Mesh(new THREE.ExtrudeGeometry(shape, { depth: sm.hoop_depth, bevelEnabled: false, curveSegments: 96 }),
      new THREE.MeshStandardMaterial({ color: 0xd9bf8c, roughness: 0.8 }));
    hoopMesh.position.z = sm.hoop_z0;
    scene.add(hoopMesh);
  }
  if (sm.on_table) {
    const p = meshData.fabric_vertices; let r = 0;
    for (let i = 0; i < p.length; i += 3) r = Math.max(r, Math.hypot(p[i], p[i + 1]));
    tableMesh = new THREE.Mesh(new THREE.PlaneGeometry(3 * r, 3 * r),
      new THREE.MeshStandardMaterial({ color: 0xb59a7a, roughness: 1, transparent: true, opacity: 0.55, side: THREE.DoubleSide }));
    tableMesh.position.z = -0.01;
    scene.add(tableMesh);
  }
  $("showFlat").checked = false;
  lastSummary = sm;
  applyPositions();
  fitView();
  const shrink = (a, b) => `${Math.round(100 * a / b)}%`;
  const settled = sm.converged
    ? `<dt>Settled</dt><dd>yes</dd>`
    : `<dt>Settled</dt><dd>not fully</dd>`;
  $("summary").innerHTML = `<div class="title">Predicted shape after release</div>
    <dl><dt>Footprint</dt><dd>${sm.released_x} × ${sm.released_y} mm</dd>
    <dt>vs. printed</dt><dd>${shrink(sm.released_x, sm.printed_x)} × ${shrink(sm.released_y, sm.printed_y)}</dd>
    ${sm.hoop_d ? `<dt>Hoop</dt><dd>${+(sm.hoop_d / HOOP_MM[hoopUnit]).toFixed(2)} ${hoopUnit} (${Math.round(sm.hoop_d)} mm)</dd>` : ""}
    ${sm.on_table ? `<dt>On table</dt><dd>yes, ${sm.weight_g} g</dd>` : ""}
    ${settled}
    <dt>Line detail</dt><dd>${sm.line_detail === "accurate" ? "line-accurate" : "standard"}</dd>
    <dt>Resin area vs design</dt><dd>${Math.round(100 * sm.resin_match)}%</dd>
    <dt>Triangles</dt><dd>${sm.triangles}</dd>
    <dt>Solve time</dt><dd>${sm.seconds} s</dd></dl>
    ${sm.converged ? "" : `<div class="warn">The solver stopped before the shape fully settled (leftover force ${sm.leftover_force_mN} mN). The shape is usually close; try Fine quality to confirm.</div>`}
    <div class="hint">Material values are placeholders until measured.</div>`;
  $("dlStl").href = `/api/job/${state.job}/result.stl`;
  $("dlObj").href = `/api/job/${state.job}/result.obj`;
  $("progressMsg").textContent = "Done";
}

// ---------- tabs ----------
function selectTab(which) {
  const shape = which === "shape";
  $("viewPattern").hidden = shape; $("viewShape").hidden = !shape;
  $("tabPattern").classList.toggle("active", !shape); $("tabShape").classList.toggle("active", shape);
  $("tabPattern").setAttribute("aria-selected", String(!shape)); $("tabShape").setAttribute("aria-selected", String(shape));
  if (shape) { $("tabShape").disabled = false; resize3d(); } else drawPattern();
}
$("tabPattern").addEventListener("click", () => selectTab("pattern"));
$("tabShape").addEventListener("click", () => selectTab("shape"));

fetch("/api/defaults").then((r) => r.json()).then((d) => { $("fabric_E").value = d.fabric_E; $("fabric_t").value = d.fabric_t; $("fabric_B").value = d.fabric_B; });
