// 3D view of one hull for the hull progress dashboard. Each ERP block is drawn with the digital twin's own
// block model (Unity Resources OBJ, served by the portal per hull): erected blocks in full paint, the rest of the
// ship faintly transparent. Until the models arrive (or for a block without one) the ERP box stands in.
// Picking uses invisible boxes, not the detailed meshes. Renders on demand: only while the camera moves.
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';

// Same paint names and colours as the twin (apps/twin/pipeline/generate_models.py PALETTE, Unity ShipPalette).
const PAINT = {
  antifouling: [.55, .13, .10], boottop: [.08, .08, .09], topside: [.16, .22, .33], deck: [.36, .45, .38],
  primer: [.56, .54, .50], trunk: [.62, .65, .66], fitting: [.86, .87, .87], pipe: [.74, .76, .78],
  machinery: [.24, .35, .30], superstructure: [.93, .93, .91], glass: [.10, .15, .22], funnel: [.93, .93, .91],
  funnelband: [.10, .32, .62], bronze: [.76, .56, .26], weld: [.30, .27, .25],
};
const GHOST_OPACITY = .16;
const GAP = .18;
const CAMERA_MS = 650;
const easeInOut = t => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

export function createScene(canvas, options) {
  const renderer = new THREE.WebGLRenderer({canvas, antialias: true, powerPreference: 'high-performance'});
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.1;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), .04).texture;
  const camera = new THREE.PerspectiveCamera(36, 1, 1, 5000);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = .09;
  controls.maxPolarAngle = Math.PI * .495;
  controls.minDistance = 15;
  controls.maxDistance = 1200;

  scene.add(new THREE.HemisphereLight(0xe4edf5, 0x1a2230, .95));
  const sun = new THREE.DirectionalLight(0xffffff, 1.7);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.bias = -.0004;
  sun.shadow.normalBias = .4;
  scene.add(sun, sun.target);

  const floor = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshStandardMaterial({color: 0x2a313b, roughness: .95}));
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

  // Materials: painted (erected) and the same paints faint (not yet erected); boxes use the state colours.
  const paints = {}, ghosts = {};
  for (const [name, rgb] of Object.entries(PAINT)) {
    const color = new THREE.Color().setRGB(...rgb, THREE.SRGBColorSpace);
    const glass = name === 'glass';
    paints[name] = new THREE.MeshStandardMaterial({color, roughness: glass ? .1 : .62, metalness: glass ? .4 : .25});
    ghosts[name] = new THREE.MeshStandardMaterial({color, roughness: .8, metalness: 0, transparent: true,
      opacity: GHOST_OPACITY, depthWrite: false});
  }
  const boxMaterials = {};
  function paintBoxes() {
    const colors = options.colors();
    for (const [state, value] of Object.entries(colors)) {
      const solid = state === 'done';
      boxMaterials[state] ||= new THREE.MeshStandardMaterial();
      Object.assign(boxMaterials[state], {transparent: !solid, opacity: solid ? 1 : GHOST_OPACITY, depthWrite: solid,
        roughness: .6, metalness: .2});
      boxMaterials[state].color.set(value || '#888888');
      boxMaterials[state].needsUpdate = true;
    }
    const background = new THREE.Color(options.background() || '#1e232e');
    scene.background = background;
    scene.fog = new THREE.Fog(background, 700, 2200);
  }
  paintBoxes();

  let blocks = [];      // {id, group, proxy, visual, modelled, size, cog, state}
  let byId = new Map();
  let bounds = new THREE.Box3();
  let origin = {x: 0, y: 0, z: 0};
  let generation = 0;
  let cameraMove = null;
  let frame = 0;
  let selected = null;

  function clear() {
    generation++;
    for (const block of blocks) {
      block.proxy.geometry.dispose();
      if (block.visual.geometry !== block.proxy.geometry) block.visual.geometry.dispose();
    }
    root.clear();
    blocks = [];
    byId = new Map();
    selected = null;
    selection.visible = false;
  }

  function stateMaterials(block) {
    if (!block.modelled) return boxMaterials[block.state] || boxMaterials.pending;
    const set = block.state === 'done' ? paints : ghosts;
    return block.visual.userData.paints.map(name => set[name] || set.primer);
  }
  function applyState(block) {
    block.visual.material = stateMaterials(block);
    block.visual.castShadow = block.state === 'done';
    block.visual.renderOrder = block.state === 'done' ? 0 : 1;
  }

  // items: [{id, box, cog}] in hull coordinates; states: 'done' | 'pending' per item.
  function load(hull, items, states) {
    clear();
    if (!items.length) { request(); return Promise.resolve(0); }
    const all = new THREE.Box3();
    for (const {box: [x0, x1, y0, y1, z0, z1]} of items) {
      all.expandByPoint(new THREE.Vector3(x0, z0, -y0));
      all.expandByPoint(new THREE.Vector3(x1, z1, -y1));
    }
    const center = all.getCenter(new THREE.Vector3());
    origin = {x: center.x, y: all.min.y, z: center.z};
    items.forEach((item, index) => {
      const [x0, x1, y0, y1, z0, z1] = item.box;
      const size = [Math.max(.2, x1 - x0 - GAP), Math.max(.2, z1 - z0 - GAP), Math.max(.2, y1 - y0 - GAP)];
      const geometry = new THREE.BoxGeometry(...size);
      const proxy = new THREE.Mesh(geometry);
      proxy.visible = false;
      proxy.userData.id = item.id;
      const visual = new THREE.Mesh(geometry);
      visual.receiveShadow = true;
      const group = new THREE.Group();
      group.position.set((x0 + x1) / 2 - origin.x, (z0 + z1) / 2 - origin.y, -(y0 + y1) / 2 - origin.z);
      group.add(proxy, visual);
      root.add(group);
      const block = {id: item.id, group, proxy, visual, modelled: false, size, cog: item.cog, state: states[index]};
      applyState(block);
      blocks.push(block);
      byId.set(item.id, block);
    });
    layout();
    return loadModels(hull, generation);
  }

  // Floor, light and camera around the hull.
  function layout() {
    bounds = new THREE.Box3().setFromObject(root);
    const span = bounds.getSize(new THREE.Vector3());
    const reach = Math.max(span.x, span.z, 60);
    floor.scale.set(reach * 3, reach * 3, 1);
    floor.position.y = -.05;
    if (grid) { scene.remove(grid); grid.geometry.dispose(); grid.material.dispose(); }
    grid = new THREE.GridHelper(reach * 3, Math.round(reach * 3 / 10), 0x3d4757, 0x313a47);
    grid.position.y = -.02;
    grid.material.transparent = true;
    grid.material.opacity = .5;
    scene.add(grid);
    sun.position.set(reach * .55, reach * 1.1, reach * .75);
    const s = reach * .9;
    Object.assign(sun.shadow.camera, {left: -s, right: s, top: s, bottom: -s, near: 1, far: reach * 4});
    sun.shadow.camera.updateProjectionMatrix();
    const target = pose('iso');
    camera.position.copy(target.position).multiplyScalar(1.6).add(new THREE.Vector3(0, reach * .35, 0));
    controls.target.copy(target.target);
    moveCamera(target, options.reduced());
  }

  // Twin OBJ text: "v x y z", "usemtl name", "f a b c ...". Vertices are around the block's centre of gravity.
  function parse(text) {
    const vertices = [], groups = new Map();
    let current = null;
    for (const line of text.split('\n')) {
      const kind = line.charCodeAt(0);
      if (kind === 118) {          // v
        const [, x, y, z] = line.split(' ');
        vertices.push(+x, +y, +z);
      } else if (kind === 117) {   // usemtl
        const name = line.slice(7).trim();
        if (!groups.has(name)) groups.set(name, []);
        current = groups.get(name);
      } else if (kind === 102) {   // f
        if (!current) { groups.set('primer', groups.get('primer') || []); current = groups.get('primer'); }
        const parts = line.split(' ');
        const a = (parseInt(parts[1], 10) - 1) * 3;
        for (let i = 2; i + 1 < parts.length; i++) {
          const b = (parseInt(parts[i], 10) - 1) * 3, c = (parseInt(parts[i + 1], 10) - 1) * 3;
          current.push(vertices[a], vertices[a + 1], vertices[a + 2], vertices[b], vertices[b + 1], vertices[b + 2],
            vertices[c], vertices[c + 1], vertices[c + 2]);
        }
      }
    }
    let count = 0;
    for (const values of groups.values()) count += values.length;
    const positions = new Float32Array(count);
    const geometry = new THREE.BufferGeometry();
    const names = [];
    let offset = 0;
    for (const [name, values] of groups) {
      if (!values.length) continue;
      positions.set(values, offset);
      geometry.addGroup(offset / 3, values.length / 3, names.length);
      names.push(name);
      offset += values.length;
    }
    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    geometry.computeVertexNormals();
    return {geometry, names};
  }

  async function loadModels(hull, ticket) {
    let models;
    try {
      const response = await fetch('/hull-progress/models/' + encodeURIComponent(hull));
      if (!response.ok) return 0;
      models = await response.json();
    } catch {
      return 0;
    }
    let placed = 0, since = performance.now();
    for (const block of blocks) {
      if (ticket !== generation) return placed;
      const text = models[block.id];
      if (!text || !block.cog) continue;
      const {geometry, names} = parse(text);
      // The model's origin is the block's centre of gravity, not the box centre.
      const [cx, cy, cz] = block.cog;
      block.visual.position.set(cx - origin.x - block.group.position.x, cz - origin.y - block.group.position.y,
        -cy - origin.z - block.group.position.z);
      block.visual.geometry = geometry;
      block.visual.userData.paints = names;
      block.modelled = true;
      applyState(block);
      placed++;
      if (performance.now() - since > 12) {   // stay responsive on big hulls: yield every ~12 ms
        request();
        await new Promise(resolve => setTimeout(resolve));
        since = performance.now();
      }
    }
    request();
    return ticket === generation ? placed : 0;
  }

  function pose(name) {
    const span = bounds.getSize(new THREE.Vector3());
    const mid = bounds.getCenter(new THREE.Vector3());
    const length = Math.max(span.x, 40);
    const fov = THREE.MathUtils.degToRad(camera.fov);
    const distance = (length * .6) / Math.tan(fov / 2) / Math.max(.8, Math.min(1.6, camera.aspect));
    const target = new THREE.Vector3(mid.x, mid.y * .55, mid.z);
    const spread = {iso: 1, side: 1.2, top: 1.15}[name] || 1;
    const direction = {
      iso: new THREE.Vector3(.62, .42, .66),
      side: new THREE.Vector3(0, .1, 1),
      top: new THREE.Vector3(0, 1, .02),
    }[name] || new THREE.Vector3(.62, .42, .66);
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

  function applyFilter(hidden) {
    blocks.forEach(block => { block.group.visible = !hidden.has(block.state); });
    if (selected && !selected.group.visible) selection.visible = false;
    request();
  }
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
    paintBoxes();
    blocks.forEach(applyState);
    request();
  }

  // Pointer: hover shows a tooltip, a click (not a drag) opens the block. Erected blocks win over faint ones.
  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  let down = null, hoverFrame = 0, hovered = null;
  function pick(event) {
    const rect = canvas.getBoundingClientRect();
    pointer.set(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1);
    raycaster.setFromCamera(pointer, camera);
    const shown = blocks.filter(b => b.group.visible);
    const hit = raycaster.intersectObjects(shown.filter(b => b.state === 'done').map(b => b.proxy), false)[0]
      || raycaster.intersectObjects(shown.map(b => b.proxy), false)[0];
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
    if (controls.update()) busy = true;
    renderer.render(scene, camera);
    if (busy && !document.hidden) request();
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) request(); });
  resize();

  return {load, applyFilter, highlight, setView, recolor};
}
