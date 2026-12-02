// 3D erection view for the hull progress dashboard: one box per ERP block (block_geometry, hull coordinates),
// coloured by its state on the chosen day. Erected blocks drop into place like a crane lift when the timeline plays.
// Renders on demand: only while the camera moves or a block is landing, never in an idle loop.
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';

const SOLID = new Set(['done', 'late', 'scheduled']);
const GAP = 0.18;          // metres trimmed from each box so neighbouring blocks read as separate pieces
const DROP = 26;           // metres above the berth a block starts its landing from
const LAND_MS = 650;       // --siws-dur-camera
const CAMERA_MS = 650;
const easeOut = t => 1 - Math.pow(1 - t, 3);
const easeInOut = t => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

export function createScene(canvas, options) {
  const renderer = new THREE.WebGLRenderer({canvas, antialias: true, powerPreference: 'high-performance'});
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), .04).texture;
  const camera = new THREE.PerspectiveCamera(38, 1, 1, 4000);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = .09;
  controls.maxPolarAngle = Math.PI * .495;
  controls.minDistance = 20;
  controls.maxDistance = 900;

  scene.add(new THREE.HemisphereLight(0xdfe8f2, 0x1a2230, .9));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.bias = -.0004;
  scene.add(sun, sun.target);

  // Dock floor and berth lines for scale; the hull sits on it.
  const floorMaterial = new THREE.MeshStandardMaterial({color: 0x2a313b, roughness: .95, metalness: 0});
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), floorMaterial);
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);
  let grid = null;

  const root = new THREE.Group();
  scene.add(root);
  const selection = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1)),
    new THREE.LineBasicMaterial({color: 0xffffff, transparent: true, opacity: .95, depthTest: false}));
  selection.renderOrder = 10;
  selection.visible = false;
  scene.add(selection);

  const materials = {};
  const edgeMaterials = {};
  function paint() {
    const colors = options.colors();
    for (const [state, value] of Object.entries(colors)) {
      const color = new THREE.Color(value || '#888888');
      const solid = SOLID.has(state);
      materials[state] ||= new THREE.MeshStandardMaterial();
      Object.assign(materials[state], solid
        ? {transparent: false, opacity: 1, depthWrite: true, roughness: .55, metalness: .35}
        : {transparent: true, opacity: state === 'building' ? .22 : .08, depthWrite: false, roughness: .8, metalness: 0});
      materials[state].color.copy(color);
      materials[state].needsUpdate = true;
      edgeMaterials[state] ||= new THREE.LineBasicMaterial({transparent: true});
      edgeMaterials[state].color.copy(solid ? color.clone().multiplyScalar(.55) : color);
      edgeMaterials[state].opacity = solid ? .9 : (state === 'building' ? .75 : .38);
    }
    const background = new THREE.Color(options.background() || '#1e232e');
    scene.background = background;
    scene.fog = new THREE.Fog(background, 500, 1600);
  }
  paint();

  let blocks = [];            // {id, group, mesh, base, state}
  let byId = new Map();
  let bounds = new THREE.Box3();
  const landings = new Map(); // block -> start time
  let cameraMove = null;
  let frame = 0;

  function clear() {
    for (const block of blocks) {
      block.mesh.geometry.dispose();
      block.edges.geometry.dispose();
    }
    root.clear();
    blocks = [];
    byId = new Map();
    landings.clear();
    selection.visible = false;
  }

  function load(items) {
    clear();
    if (!items.length) { request(); return; }
    const all = new THREE.Box3();
    for (const item of items) {
      const [x0, x1, y0, y1, z0, z1] = item.box;
      all.expandByPoint(new THREE.Vector3(x0, z0, -y0));
      all.expandByPoint(new THREE.Vector3(x1, z1, -y1));
    }
    const center = all.getCenter(new THREE.Vector3());
    const floorY = all.min.y;
    for (const item of items) {
      const [x0, x1, y0, y1, z0, z1] = item.box;
      const size = [Math.max(.2, x1 - x0 - GAP), Math.max(.2, z1 - z0 - GAP), Math.max(.2, y1 - y0 - GAP)];
      const geometry = new THREE.BoxGeometry(...size);
      const mesh = new THREE.Mesh(geometry, materials.planned);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      mesh.userData.id = item.id;
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geometry), edgeMaterials.planned);
      const group = new THREE.Group();
      group.add(mesh, edges);
      const base = (z0 + z1) / 2 - floorY;
      group.position.set((x0 + x1) / 2 - center.x, base, -(y0 + y1) / 2 - center.z);
      root.add(group);
      const block = {id: item.id, group, mesh, edges, base, size, state: 'planned'};
      blocks.push(block);
      byId.set(item.id, block);
    }
    bounds = new THREE.Box3().setFromObject(root);
    const span = bounds.getSize(new THREE.Vector3());
    const reach = Math.max(span.x, span.z, 60);
    floor.scale.set(reach * 3, reach * 3, 1);
    floor.position.y = -.05;
    if (grid) { scene.remove(grid); grid.geometry.dispose(); grid.material.dispose(); }
    grid = new THREE.GridHelper(reach * 3, Math.round(reach * 3 / 10), 0x3d4757, 0x313a47);
    grid.position.y = -.02;
    grid.material.transparent = true;
    grid.material.opacity = .55;
    scene.add(grid);
    sun.position.set(reach * .6, reach * 1.1, reach * .7);
    sun.target.position.set(0, 0, 0);
    const s = reach * .9;
    Object.assign(sun.shadow.camera, {left: -s, right: s, top: s, bottom: -s, near: 1, far: reach * 4});
    sun.shadow.camera.updateProjectionMatrix();
    // Intro: start wide and high, settle on the oblique view.
    const target = pose('iso');
    camera.position.copy(target.position).multiplyScalar(1.7).add(new THREE.Vector3(0, reach * .4, 0));
    controls.target.copy(target.target);
    moveCamera(target, options.reduced());
  }

  function pose(name) {
    const span = bounds.getSize(new THREE.Vector3());
    const mid = bounds.getCenter(new THREE.Vector3());
    const length = Math.max(span.x, 40);
    const fov = THREE.MathUtils.degToRad(camera.fov);
    const distance = (length * .62) / Math.tan(fov / 2) / Math.max(.8, Math.min(1.6, camera.aspect));
    const target = new THREE.Vector3(mid.x, mid.y * .6, mid.z);
    const spread = {iso: 1, side: 1.25, top: 1.15}[name] || 1;
    const direction = {
      iso: new THREE.Vector3(.62, .48, .62),
      side: new THREE.Vector3(0, .12, 1),
      top: new THREE.Vector3(0, 1, .02),
    }[name] || new THREE.Vector3(.62, .48, .62);
    return {position: target.clone().add(direction.normalize().multiplyScalar(distance * spread)), target};
  }

  function moveCamera(to, instant) {
    if (instant) {
      camera.position.copy(to.position);
      controls.target.copy(to.target);
      cameraMove = null;
      controls.update();
      request();
      return;
    }
    cameraMove = {from: camera.position.clone(), fromTarget: controls.target.clone(), to, start: performance.now()};
    request();
  }
  controls.addEventListener('start', () => { cameraMove = null; });
  controls.addEventListener('change', request);

  function setMaterial(block, state) {
    block.state = state;
    block.mesh.material = materials[state] || materials.planned;
    block.edges.material = edgeMaterials[state] || edgeMaterials.planned;
    block.mesh.castShadow = SOLID.has(state);
  }

  function update(states, animate) {
    const reduced = options.reduced();
    const now = performance.now();
    blocks.forEach(block => {
      const index = order.get(block.id);
      const state = index === undefined ? block.state : states[index];
      if (state === block.state) return;
      const landing = animate && !reduced && SOLID.has(state) && !SOLID.has(block.state);
      setMaterial(block, state);
      if (landing) {
        landings.set(block, now);
        block.group.position.y = block.base + DROP;
      } else {
        landings.delete(block);
        block.group.position.y = block.base;
      }
    });
    request();
  }

  let order = new Map();
  function setOrder(ids) { order = new Map(ids.map((id, index) => [id, index])); }

  function applyFilter(hidden) {
    blocks.forEach(block => { block.group.visible = !hidden.has(block.state); });
    if (selected && !selected.group.visible) selection.visible = false;
    request();
  }

  let selected = null;
  function highlight(id) {
    selected = id ? byId.get(id) || null : null;
    selection.visible = !!selected && selected.group.visible;
    if (selected) {
      selection.scale.set(selected.size[0] + .6, selected.size[1] + .6, selected.size[2] + .6);
      selection.position.copy(selected.group.position);
    }
    request();
  }

  function setView(name) { moveCamera(pose(name), options.reduced()); }

  function recolor() {
    paint();
    blocks.forEach(block => setMaterial(block, block.state));
    request();
  }

  // Pointer: hover shows a tooltip, a click (not a drag) opens the block.
  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  let down = null, hoverFrame = 0, hovered = null;
  function pick(event) {
    const rect = canvas.getBoundingClientRect();
    pointer.set(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1);
    raycaster.setFromCamera(pointer, camera);
    const visible = blocks.filter(b => b.group.visible).map(b => b.mesh);
    const solidHit = raycaster.intersectObjects(visible.filter(m => SOLID.has(byId.get(m.userData.id).state)), false)[0];
    const hit = solidHit || raycaster.intersectObjects(visible, false)[0];
    return {id: hit?.object.userData.id || null, x: event.clientX - rect.left, y: event.clientY - rect.top};
  }
  canvas.addEventListener('pointerdown', event => { down = {x: event.clientX, y: event.clientY}; });
  canvas.addEventListener('pointerup', event => {
    if (!down || Math.hypot(event.clientX - down.x, event.clientY - down.y) > 5) { down = null; return; }
    down = null;
    options.onPick(pick(event).id);
  });
  canvas.addEventListener('pointermove', event => {
    if (event.pointerType !== 'mouse' || event.buttons) return;
    cancelAnimationFrame(hoverFrame);
    hoverFrame = requestAnimationFrame(() => {
      const hit = pick(event);
      if (hit.id !== hovered) canvas.style.cursor = hit.id ? 'pointer' : '';
      hovered = hit.id;
      options.onHover(hit.id, hit.x, hit.y);
    });
  });
  canvas.addEventListener('pointerleave', () => { hovered = null; options.onHover(null); });

  function resize() {
    const width = canvas.clientWidth, height = canvas.clientHeight;
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    request();
  }
  new ResizeObserver(resize).observe(canvas);

  function request() {
    if (!frame) frame = requestAnimationFrame(render);
  }
  function render(now) {
    frame = 0;
    let busy = false;
    if (cameraMove) {
      const t = Math.min(1, (now - cameraMove.start) / CAMERA_MS);
      const k = easeInOut(t);
      camera.position.lerpVectors(cameraMove.from, cameraMove.to.position, k);
      controls.target.lerpVectors(cameraMove.fromTarget, cameraMove.to.target, k);
      if (t >= 1) cameraMove = null; else busy = true;
    }
    for (const [block, start] of landings) {
      const t = Math.min(1, (now - start) / LAND_MS);
      block.group.position.y = block.base + DROP * (1 - easeOut(t));
      if (selected === block) selection.position.copy(block.group.position);
      if (t >= 1) landings.delete(block); else busy = true;
    }
    if (controls.update()) busy = true;
    renderer.render(scene, camera);
    if (busy && !document.hidden) request();
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) request(); });
  resize();

  return {
    load(items, ids) { setOrder(ids); load(items); },
    update, applyFilter, highlight, setView, recolor,
  };
}
