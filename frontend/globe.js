import * as THREE from './vendor/three.module.min.js';

const COLORS = {
  node: 0xdce6f2,
  active: 0x35c6d8,
  core: 0x8b7cff,
  success: 0x36c98f,
  warning: 0xe6ad55,
  error: 0xf06464,
  muted: 0x8491a3,
  grid: 0x202a36,
  background: 0x080b10,
};

const STATE_STYLE = {
  idle: { color: COLORS.node, emissive: 0x3d4c60, intensity: 0.4, opacity: 1 },
  active: { color: COLORS.active, emissive: COLORS.active, intensity: 0.9, opacity: 1 },
  waiting: { color: COLORS.warning, emissive: COLORS.warning, intensity: 0.75, opacity: 1 },
  failed: { color: COLORS.error, emissive: COLORS.error, intensity: 0.75, opacity: 1 },
  unavailable: { color: COLORS.muted, emissive: 0x000000, intensity: 0, opacity: 0.42 },
};

const GRID_RADIUS = 2.85;
const NODE_RADIUS = 2.38;
const CORE_RADIUS = 0.6;
const AUTO_ROTATE_SPEED = 0.045;
const IDLE_RESUME_MS = 9000;

export class NeuralGlobe {
  constructor({ canvas, labelLayer, tooltip, onSelect, onFocus }) {
    this.canvas = canvas;
    this.labelLayer = labelLayer;
    this.tooltip = tooltip;
    this.onSelect = onSelect || (() => {});
    this.onFocus = onFocus || (() => {});

    this.nodes = new Map();
    this.edges = [];
    this.nodeMeshes = [];
    this.subsystemIds = '';
    this.selectedId = null;
    this.hoveredId = null;
    this.focusId = null;
    this.focusId = null;
    this.autoRotate = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.running = false;
    this.visible = true;
    this.frame = 0;
    this.lastInteraction = performance.now();
    this.targetDistance = 8.8;
    this.fitDistance = 8.8;

    this.targetRotation = { x: 0.16, y: -0.42 };
    this.velocity = { x: 0, y: 0 };
    this.pointer = new THREE.Vector2(-10, -10);
    this.dragging = false;
    this.dragDistance = 0;
    this.lastPointer = { x: 0, y: 0 };

    this._initRenderer();
    this._initScene();
    this._initInteraction();
    this._observeVisibility();
    this._resize();
    this.start();
  }

  // ------------------------------------------------------------- rendering
  _initRenderer() {
    this.renderer = new THREE.WebGLRenderer({
      canvas: this.canvas,
      antialias: true,
      alpha: true,
      powerPreference: 'high-performance',
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    this.renderer.setClearColor(COLORS.background, 0);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
  }

  _initScene() {
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(40, 1, 0.1, 100);
    this.camera.position.set(0, 0.7, this.fitDistance);
    this.camera.lookAt(0, 0, 0);

    this.scene.add(new THREE.AmbientLight(0xdfe9f5, 0.9));
    const key = new THREE.DirectionalLight(0xffffff, 1.25);
    key.position.set(4.5, 6.5, 5);
    this.scene.add(key);
    const rim = new THREE.DirectionalLight(COLORS.active, 0.35);
    rim.position.set(-5, -2.5, -4);
    this.scene.add(rim);
    const coreLight = new THREE.PointLight(COLORS.core, 18, 10, 2);
    coreLight.position.set(0, 0, 0);
    this.scene.add(coreLight);

    this.globe = new THREE.Group();
    this.globe.rotation.set(this.targetRotation.x, this.targetRotation.y, 0);
    this.scene.add(this.globe);

    this._buildCore();
    this._buildGrid();

    this.raycaster = new THREE.Raycaster();
    this.raycaster.params.Line.threshold = 0.1;
    this.clock = new THREE.Clock();
  }

  _buildCore() {
    const coreGeometry = new THREE.IcosahedronGeometry(CORE_RADIUS, 1);
    const coreMaterial = new THREE.MeshStandardMaterial({
      color: COLORS.core,
      emissive: 0x4a3f96,
      emissiveIntensity: 0.7,
      metalness: 0.2,
      roughness: 0.38,
      flatShading: true,
      transparent: true,
      opacity: 1,
    });
    this.core = new THREE.Mesh(coreGeometry, coreMaterial);
    this.globe.add(this.core);

    const shellGeometry = new THREE.IcosahedronGeometry(CORE_RADIUS * 1.85, 1);
    const shellMaterial = new THREE.MeshBasicMaterial({
      color: COLORS.active,
      wireframe: true,
      transparent: true,
      opacity: 0.12,
    });
    this.shell = new THREE.Mesh(shellGeometry, shellMaterial);
    this.globe.add(this.shell);

    const haloGeometry = new THREE.IcosahedronGeometry(0.16, 1);
    const haloMaterial = new THREE.MeshBasicMaterial({
      color: COLORS.active,
      wireframe: true,
      transparent: true,
      opacity: 0.4,
    });
    this.halo = new THREE.Mesh(haloGeometry, haloMaterial);
    this.halo.visible = false;
    this.globe.add(this.halo);

    this.corePulse = 0;
  }

  _buildGrid() {
    const material = new THREE.LineBasicMaterial({
      color: COLORS.grid,
      transparent: true,
      opacity: 0.8,
    });
    const grid = new THREE.Group();

    for (const degrees of [-60, -30, 0, 30, 60]) {
      const phi = THREE.MathUtils.degToRad(degrees);
      const radius = GRID_RADIUS * Math.cos(phi);
      const y = GRID_RADIUS * Math.sin(phi);
      const points = [];
      for (let step = 0; step <= 96; step += 1) {
        const theta = (step / 96) * Math.PI * 2;
        points.push(new THREE.Vector3(Math.cos(theta) * radius, y, Math.sin(theta) * radius));
      }
      grid.add(new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(points), material));
    }

    for (let index = 0; index < 6; index += 1) {
      const points = [];
      for (let step = 0; step <= 96; step += 1) {
        const theta = (step / 96) * Math.PI * 2;
        points.push(
          new THREE.Vector3(Math.cos(theta) * GRID_RADIUS, Math.sin(theta) * GRID_RADIUS, 0)
        );
      }
      const ring = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(points), material);
      ring.rotation.y = (index / 6) * Math.PI;
      grid.add(ring);
    }

    grid.rotation.z = THREE.MathUtils.degToRad(8);
    this.globe.add(grid);
    this.grid = grid;
  }

  // ------------------------------------------------------------------ data
  applyStatus(subsystems) {
    if (!Array.isArray(subsystems) || subsystems.length === 0) {
      return;
    }
    const ids = subsystems.map((item) => item.id).join('|');
    if (ids !== this.subsystemIds) {
      this._buildNodes(subsystems);
      this.subsystemIds = ids;
    }
    for (const subsystem of subsystems) {
      const node = this.nodes.get(subsystem.id);
      if (!node) {
        continue;
      }
      node.data = subsystem;
      this._setNodeState(node, subsystem.state || 'idle');
    }
    if (this.selectedId && !this.nodes.has(this.selectedId)) {
      this.selectedId = null;
    }
    this._syncHalo();
  }

  _buildNodes(subsystems) {
    for (const node of this.nodes.values()) {
      this.globe.remove(node.mesh);
      node.mesh.geometry.dispose();
      node.mesh.material.dispose();
      node.label.remove();
    }
    for (const edge of this.edges) {
      this.globe.remove(edge.line);
      edge.line.geometry.dispose();
      edge.line.material.dispose();
    }
    this.nodes.clear();
    this.edges = [];
    this.nodeMeshes = [];
    this.hoveredId = null;

    const count = subsystems.length;
    const goldenAngle = Math.PI * (3 - Math.sqrt(5));
    const geometry = new THREE.IcosahedronGeometry(0.105, 1);

    subsystems.forEach((subsystem, index) => {
      const y = 1 - ((index + 0.5) / count) * 2;
      const radiusAtY = Math.sqrt(Math.max(0, 1 - y * y));
      const theta = goldenAngle * index;
      const position = new THREE.Vector3(
        Math.cos(theta) * radiusAtY,
        y,
        Math.sin(theta) * radiusAtY
      ).multiplyScalar(NODE_RADIUS);

      const material = new THREE.MeshStandardMaterial({
        color: COLORS.node,
        emissive: 0x3d4c60,
        emissiveIntensity: 0.4,
        metalness: 0.05,
        roughness: 0.5,
        flatShading: true,
        transparent: true,
        opacity: 1,
      });
      const mesh = new THREE.Mesh(geometry, material);
      mesh.position.copy(position);
      mesh.userData.id = subsystem.id;
      this.globe.add(mesh);

      const label = document.createElement('div');
      label.className = 'node-label';
      label.dataset.state = 'idle';
      label.textContent = subsystem.name;
      this.labelLayer.append(label);

      this.nodes.set(subsystem.id, {
        id: subsystem.id,
        data: subsystem,
        mesh,
        label,
        basePosition: position,
        state: 'idle',
        pulse: 0,
        scale: 1,
      });
      this.nodeMeshes.push(mesh);
    });

    this._buildEdges(subsystems);
  }

  _buildEdges(subsystems) {
    const seen = new Set();
    const edgeMaterial = () =>
      new THREE.LineBasicMaterial({
        color: COLORS.grid,
        transparent: true,
        opacity: 0.65,
      });

    for (const subsystem of subsystems) {
      for (const targetId of subsystem.connections || []) {
        const target = this.nodes.get(targetId);
        const source = this.nodes.get(subsystem.id);
        if (!target || !source) {
          continue;
        }
        const key = [subsystem.id, targetId].sort().join('|');
        if (seen.has(key)) {
          continue;
        }
        seen.add(key);
        const line = new THREE.Line(
          new THREE.BufferGeometry().setFromPoints([
            source.basePosition,
            target.basePosition,
          ]),
          edgeMaterial()
        );
        this.globe.add(line);
        this.edges.push({
          line,
          a: subsystem.id,
          b: targetId,
          activity: 0,
        });
      }
    }
  }

  _setNodeState(node, state) {
    const style = STATE_STYLE[state] || STATE_STYLE.idle;
    node.state = style ? state : 'idle';
    node.mesh.material.color.setHex(style.color);
    node.mesh.material.emissive.setHex(style.emissive);
    node.mesh.material.opacity = style.opacity;
    node.mesh.material.transparent = style.opacity < 1;
    node.label.dataset.state = node.state;
    node.label.textContent = node.data.name;
  }

  markActivity(id, level = 'info') {
    const node = this.nodes.get(id);
    if (node) {
      node.pulse = 1;
    }
    if (id === 'core') {
      this.corePulse = 0.8;
    }
    for (const edge of this.edges) {
      if (edge.a === id || edge.b === id) {
        edge.activity = Math.max(edge.activity, level === 'error' ? 1 : 0.85);
      }
    }
  }

  select(id) {
    this.selectedId = id;
    this.focusId = null;
    for (const [nodeId, node] of this.nodes) {
      node.label.classList.toggle('is-selected', nodeId === id);
    }
    this._syncHalo();
    if (id) {
      this.lastInteraction = performance.now();
    }
  }

  focus(id) {
    const node = this.nodes.get(id);
    if (!node) {
      return;
    }
    this.select(id);
    this.focusId = id;
    const position = node.basePosition.clone().normalize();
    const horizontal = Math.hypot(position.x, position.z);
    this.targetRotation.x = THREE.MathUtils.clamp(
      Math.atan2(position.y, horizontal),
      -1.35,
      1.35
    );
    this.targetRotation.y = Math.atan2(-position.x, position.z);
    this.targetDistance = this.fitDistance * 0.8;
    this.velocity = { x: 0, y: 0 };
    this.lastInteraction = performance.now();
    this.onFocus(id);
  }

  resetView() {
    this.focusId = null;
    this.targetRotation = { x: 0.16, y: -0.42 };
    this.targetDistance = this.fitDistance;
    this.velocity = { x: 0, y: 0 };
    this.lastInteraction = performance.now();
  }

  setAutoRotate(enabled) {
    this.autoRotate = Boolean(enabled);
  }

  _syncHalo() {
    const node = this.nodes.get(this.selectedId);
    if (!node) {
      this.halo.visible = false;
      return;
    }
    this.halo.visible = true;
    this.halo.position.copy(node.basePosition);
  }

  // ------------------------------------------------------------- animation
  start() {
    if (this.running) {
      return;
    }
    this.running = true;
    this.clock.getDelta();
    const loop = () => {
      if (!this.running) {
        return;
      }
      this.frame = requestAnimationFrame(loop);
      const delta = Math.min(this.clock.getDelta(), 0.05);
      this._update(delta);
      this.renderer.render(this.scene, this.camera);
    };
    this.frame = requestAnimationFrame(loop);
  }

  stop() {
    this.running = false;
    cancelAnimationFrame(this.frame);
  }

  _update(delta) {
    const now = performance.now();
    const idleFor = now - this.lastInteraction;

    if (this.focusId) {
      const node = this.nodes.get(this.focusId);
      if (node) {
        const position = node.basePosition.clone().normalize();
        const horizontal = Math.hypot(position.x, position.z);
        this.targetRotation.x = THREE.MathUtils.clamp(
          Math.atan2(position.y, horizontal),
          -1.35,
          1.35
        );
        this.targetRotation.y = Math.atan2(-position.x, position.z);
      }
    } else if (
      this.autoRotate &&
      !this.dragging &&
      !this.hoveredId &&
      idleFor > 1800
    ) {
      this.targetRotation.y += delta * AUTO_ROTATE_SPEED;
    }

    if (!this.dragging) {
      this.targetRotation.y += this.velocity.x * delta;
      this.targetRotation.x = THREE.MathUtils.clamp(
        this.targetRotation.x + this.velocity.y * delta,
        -1.35,
        1.35
      );
      const damping = Math.exp(-delta * 5);
      this.velocity.x *= damping;
      this.velocity.y *= damping;
    }

    const ease = 1 - Math.exp(-delta * 9);
    this.globe.rotation.x += (this.targetRotation.x - this.globe.rotation.x) * ease;
    this.globe.rotation.y += (this.targetRotation.y - this.globe.rotation.y) * ease;

    this.camera.position.z += (this.targetDistance - this.camera.position.z) * (1 - Math.exp(-delta * 7));
    this.camera.lookAt(0, 0, 0);

    this.core.rotation.y += delta * 0.06;
    this.core.rotation.x += delta * 0.02;
    this.shell.rotation.y -= delta * 0.04;
    this.shell.rotation.z += delta * 0.015;

    this.corePulse = Math.max(0, this.corePulse - delta * 0.9);
    const focusEase = Math.min(1, delta * 6);
    const coreOpacity = this.focusId ? 0.3 : 1;
    const coreScale = this.focusId ? 0.85 : 1;
    this.core.material.opacity += (coreOpacity - this.core.material.opacity) * focusEase;
    this.core.scale.x += (coreScale - this.core.scale.x) * focusEase;
    this.core.scale.y = this.core.scale.x;
    this.core.scale.z = this.core.scale.x;
    this.shell.material.opacity += ((this.focusId ? 0.05 : 0.12) - this.shell.material.opacity) * focusEase;
    this.core.material.emissiveIntensity =
      (0.7 + this.corePulse * 0.9) * (this.focusId ? 0.55 : 1);

    const selected = this.selectedId;
    for (const node of this.nodes.values()) {
      node.pulse = Math.max(0, node.pulse - delta * 0.8);
      const isHovered = this.hoveredId === node.id;
      const isSelected = selected === node.id;
      let scale = 1;
      if (node.state === 'active') {
        scale = 1.16;
      }
      if (isHovered) {
        scale = Math.max(scale, 1.4);
      }
      if (isSelected) {
        scale = Math.max(scale, this.focusId === node.id ? 2 : 1.5);
      }
      scale += node.pulse * 0.35;
      node.scale += (scale - node.scale) * Math.min(1, delta * 12);
      node.mesh.scale.setScalar(node.scale);

      const style = STATE_STYLE[node.state] || STATE_STYLE.idle;
      let intensity = style.intensity;
      if (node.state === 'waiting') {
        intensity = 0.55 + Math.sin(now * 0.004) * 0.25;
      }
      if (isHovered || isSelected) {
        intensity += 0.35;
      }
      intensity += node.pulse * 0.9;
      node.mesh.material.emissiveIntensity = intensity;
    }

    const activeColor = new THREE.Color(COLORS.active);
    const baseColor = new THREE.Color(COLORS.grid);
    for (const edge of this.edges) {
      edge.activity = Math.max(0, edge.activity - delta * 0.55);
      const source = this.nodes.get(edge.a);
      const target = this.nodes.get(edge.b);
      const stateActivity =
        (source && (source.state === 'active' || source.state === 'waiting')) ||
        (target && (target.state === 'active' || target.state === 'waiting'))
          ? 0.55
          : 0;
      const activity = Math.min(1, Math.max(edge.activity, stateActivity));
      edge.line.material.color.copy(baseColor).lerp(activeColor, activity);
      edge.line.material.opacity = 0.55 + activity * 0.45;
    }

    this.halo.rotation.y += delta * 0.8;
    this.halo.rotation.x += delta * 0.4;

    this._positionLabels();
  }

  _positionLabels() {
    const width = this.canvas.clientWidth;
    const height = this.canvas.clientHeight;
    if (!width || !height) {
      return;
    }
    const coreScreen = new THREE.Vector3(0, 0, 0).applyMatrix4(this.globe.matrixWorld);
    const coreCamera = coreScreen.clone().applyMatrix4(this.camera.matrixWorldInverse);
    const distance = Math.max(0.001, -coreCamera.z);
    const coreRadiusPx =
      (CORE_RADIUS / distance) * (height / (2 * Math.tan(THREE.MathUtils.degToRad(20))));

    const placed = [];
    for (const node of this.nodes.values()) {
      const world = node.basePosition.clone().applyMatrix4(this.globe.matrixWorld);
      const cameraSpace = world.clone().applyMatrix4(this.camera.matrixWorldInverse);
      const projected = world.clone().project(this.camera);
      const x = (projected.x * 0.5 + 0.5) * width;
      const y = (-projected.y * 0.5 + 0.5) * height;
      const inFront = projected.z > -1 && projected.z < 1;
      const behindCore =
        cameraSpace.z < coreCamera.z - 0.05 &&
        Math.hypot(x - width / 2, y - height / 2) < coreRadiusPx * 0.92;

      const visible = inFront && !behindCore;
      node.label.style.opacity = visible ? '1' : '0';
      if (!visible) {
        continue;
      }

      const dx = x - width / 2;
      const dy = y - height / 2;
      const length = Math.hypot(dx, dy);
      const offset = 17;
      let labelX = length < 12 ? x : x + (dx / length) * offset;
      let labelY = length < 12 ? y + offset : y + (dy / length) * offset;

      const text = node.label.textContent || '';
      const labelWidth = text.length * 6.2 + 14;
      const labelHeight = 12;
      labelX = THREE.MathUtils.clamp(labelX, labelWidth / 2 + 4, width - labelWidth / 2 - 4);
      labelY = THREE.MathUtils.clamp(labelY, 8, height - 8);

      for (let pass = 0; pass < 4; pass += 1) {
        let moved = false;
        for (const other of placed) {
          const overlapX = Math.abs(labelX - other.x) < (labelWidth + other.width) / 2 + 4;
          const overlapY = Math.abs(labelY - other.y) < labelHeight + 2;
          if (overlapX && overlapY) {
            labelY = other.y + labelHeight + 2;
            moved = true;
          }
        }
        if (!moved) {
          break;
        }
      }
      labelY = Math.min(labelY, height - 8);
      placed.push({ x: labelX, y: labelY, width: labelWidth });
      node.label.style.transform = `translate3d(${labelX}px, ${labelY}px, 0) translate(-50%, -50%)`;
    }
  }

  // ------------------------------------------------------------- interaction
  _initInteraction() {
    this._onPointerDown = (event) => {
      if (event.button !== 0 && event.pointerType === 'mouse') {
        return;
      }
      this.dragging = true;
      this.dragDistance = 0;
      this.lastPointer = { x: event.clientX, y: event.clientY };
      this.canvas.setPointerCapture(event.pointerId);
      this.canvas.classList.add('is-dragging');
      this.lastInteraction = performance.now();
    };

    this._onPointerMove = (event) => {
      const rect = this.canvas.getBoundingClientRect();
      this.pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
      this.pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;

      if (this.dragging) {
        const dx = event.clientX - this.lastPointer.x;
        const dy = event.clientY - this.lastPointer.y;
        this.dragDistance += Math.abs(dx) + Math.abs(dy);
        this.targetRotation.y += dx * 0.0062;
        this.targetRotation.x = THREE.MathUtils.clamp(
          this.targetRotation.x + dy * 0.0052,
          -1.35,
          1.35
        );
        this.velocity.x = THREE.MathUtils.clamp(dx * 0.35, -2.4, 2.4);
        this.velocity.y = THREE.MathUtils.clamp(dy * 0.28, -1.6, 1.6);
        this.focusId = null;
        this.lastPointer = { x: event.clientX, y: event.clientY };
        this.lastInteraction = performance.now();
        return;
      }

      this._updateHover(event);
    };

    this._onPointerUp = (event) => {
      if (!this.dragging) {
        return;
      }
      this.dragging = false;
      this.canvas.classList.remove('is-dragging');
      try {
        this.canvas.releasePointerCapture(event.pointerId);
      } catch {
        /* pointer already released */
      }
      if (this.dragDistance < 6) {
        const hit = this._pick();
        if (hit) {
          this.select(hit);
          this.onSelect(hit);
        } else {
          this.select(null);
          this.onSelect(null);
        }
      }
      this.lastInteraction = performance.now();
    };

    this._onPointerLeave = () => {
      if (!this.dragging) {
        this.hoveredId = null;
        this.tooltip.hidden = true;
        for (const node of this.nodes.values()) {
          node.label.classList.remove('is-hovered');
        }
      }
    };

    this._onWheel = (event) => {
      event.preventDefault();
      const factor = Math.exp(event.deltaY * 0.0011);
      this.targetDistance = THREE.MathUtils.clamp(
        this.targetDistance * factor,
        this.fitDistance * 0.5,
        this.fitDistance * 1.4
      );
      this.lastInteraction = performance.now();
    };

    this._onDoubleClick = (event) => {
      this._onPointerMove(event);
      const hit = this._pick();
      if (hit) {
        this.focus(hit);
      }
    };

    this.canvas.addEventListener('pointerdown', this._onPointerDown);
    this.canvas.addEventListener('pointermove', this._onPointerMove);
    this.canvas.addEventListener('pointerup', this._onPointerUp);
    this.canvas.addEventListener('pointercancel', this._onPointerUp);
    this.canvas.addEventListener('pointerleave', this._onPointerLeave);
    this.canvas.addEventListener('wheel', this._onWheel, { passive: false });
    this.canvas.addEventListener('dblclick', this._onDoubleClick);

    this._onResize = () => this._resize();
    this._resizeObserver = new ResizeObserver(this._onResize);
    this._resizeObserver.observe(this.canvas);
  }

  _pick() {
    this.raycaster.setFromCamera(this.pointer, this.camera);
    const hits = this.raycaster.intersectObjects(this.nodeMeshes, false);
    return hits.length > 0 ? hits[0].object.userData.id : null;
  }

  _updateHover(event) {
    const hit = this._pick();
    if (hit === this.hoveredId) {
      if (hit) {
        this._positionTooltip(event);
      }
      return;
    }
    this.hoveredId = hit;
    for (const node of this.nodes.values()) {
      node.label.classList.toggle('is-hovered', node.id === hit);
    }
    if (!hit) {
      this.tooltip.hidden = true;
      return;
    }
    const node = this.nodes.get(hit);
    this.tooltip.replaceChildren();
    const title = document.createElement('strong');
    title.textContent = node.data.name;
    const state = document.createElement('span');
    state.textContent = `${node.state} · ${node.data.detail || node.data.role || ''}`;
    this.tooltip.append(title, state);
    this.tooltip.dataset.state = node.state;
    this.tooltip.hidden = false;
    this._positionTooltip(event);
  }

  _positionTooltip(event) {
    const rect = this.canvas.getBoundingClientRect();
    const width = this.tooltip.offsetWidth || 170;
    const height = this.tooltip.offsetHeight || 54;
    let left = event.clientX - rect.left + 14;
    let top = event.clientY - rect.top + 16;
    left = Math.min(left, rect.width - width - 8);
    top = Math.min(top, rect.height - height - 8);
    this.tooltip.style.left = `${Math.max(8, left)}px`;
    this.tooltip.style.top = `${Math.max(8, top)}px`;
  }

  // --------------------------------------------------------------- lifecycle
  _observeVisibility() {
    this._onVisibility = () => this._syncRunning();
    document.addEventListener('visibilitychange', this._onVisibility);
    this._intersection = new IntersectionObserver(
      (entries) => {
        this.visible = entries.some((entry) => entry.isIntersecting);
        this._syncRunning();
      },
      { threshold: 0.05 }
    );
    this._intersection.observe(this.canvas);
  }

  _syncRunning() {
    const shouldRun = this.visible && document.visibilityState === 'visible';
    if (shouldRun) {
      this.start();
    } else {
      this.stop();
    }
  }

  _resize() {
    const width = this.canvas.clientWidth;
    const height = this.canvas.clientHeight;
    if (!width || !height) {
      return;
    }
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    const verticalFit = (GRID_RADIUS + 0.55) / Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2));
    const horizontalFit = verticalFit / Math.max(0.55, this.camera.aspect);
    this.fitDistance = Math.max(verticalFit, horizontalFit);
    this.camera.position.z = THREE.MathUtils.clamp(
      this.camera.position.z,
      this.fitDistance * 0.5,
      this.fitDistance * 1.4
    );
    this.targetDistance = THREE.MathUtils.clamp(
      this.targetDistance,
      this.fitDistance * 0.5,
      this.fitDistance * 1.4
    );
    if (Math.abs(this.targetDistance - this.fitDistance) < 0.01) {
      this.targetDistance = this.fitDistance;
    }
    this.camera.updateProjectionMatrix();
  }

  dispose() {
    this.stop();
    document.removeEventListener('visibilitychange', this._onVisibility);
    this._intersection.disconnect();
    this._resizeObserver.disconnect();
    this.canvas.removeEventListener('pointerdown', this._onPointerDown);
    this.canvas.removeEventListener('pointermove', this._onPointerMove);
    this.canvas.removeEventListener('pointerup', this._onPointerUp);
    this.canvas.removeEventListener('pointercancel', this._onPointerUp);
    this.canvas.removeEventListener('pointerleave', this._onPointerLeave);
    this.canvas.removeEventListener('wheel', this._onWheel);
    this.canvas.removeEventListener('dblclick', this._onDoubleClick);
    this.scene.traverse((object) => {
      if (object.geometry) {
        object.geometry.dispose();
      }
      if (object.material) {
        object.material.dispose();
      }
    });
    this.renderer.dispose();
  }
}
