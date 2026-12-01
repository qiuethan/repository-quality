// The coordinates belong to the map. Moving the camera never moves a node relative to its neighbors.
{
  const map = document.querySelector('[data-graph]');
  const graph = JSON.parse(map.dataset.graph);
  const outgoingEdges = edgesBy('from');
  const incomingEdges = edgesBy('to');

  function edgesBy(endpoint) {
    const index = new Map();
    for (const edge of graph.edges) {
      const key = edge[endpoint];
      if (!index.has(key)) index.set(key, []);
      index.get(key).push(edge);
    }
    return index;
  }

  const atlas = map.querySelector('.atlas');
  const viewport = atlas.querySelector('.atlas-viewport');
  const plane = atlas.querySelector('.atlas-plane');
  const wires = plane.querySelector('svg');
  const picker = atlas.querySelector('select');
  const back = atlas.querySelector('.atlas-back');
  const walkthrough = atlas.querySelector('.atlas-read');
  const expand = atlas.querySelector('.atlas-expand');
  const legend = atlas.querySelector('.atlas-legend');
  let hint = '';
  const zoomLevel = atlas.querySelector('.atlas-zoom output');
  let pageScroll = 0;
  let traced = [];
  const camera = {x: 0, y: 0, scale: 1};
  let current = '';
  let points = new Map();
  let expanded = new Set();
  let pages = {};
  let compact = false;
  let dimensions = '';
  const palette = ['#287666', '#99632b', '#61599a', '#39749c', '#a05067', '#6b7839'];

  function activeTopic() {
    const id = new URLSearchParams(location.hash.slice(1)).get('map');
    return graph.topics.includes(id) ? id : '';
  }

  function focusTopic(id) {
    if (id !== current) location.hash = id ? 'map=' + encodeURIComponent(id) : 'walkthroughs';
  }

  function stateKey() {
    return 'mindmap:' + location.pathname + '#' + current;
  }

  function readState() {
    try { return JSON.parse(sessionStorage.getItem(stateKey())) || {}; }
    catch { return {}; }
  }

  function remember(view) {
    try { sessionStorage.setItem(stateKey(), JSON.stringify({expanded: [...expanded], pages, view, full: document.body.classList.contains('map-expanded')})); }
    catch { /* Navigation also works without storage. */ }
  }

  function topic(key, caption) {
    const node = graph.nodes[key];
    return {id: key, key, label: node.title || node.label, caption, children: []};
  }

  function callTopic(key, ancestors) {
    const node = topic(key, '');
    const path = [...ancestors, key];
    node.id = JSON.stringify(path);
    node.source = key;
    if (ancestors.includes(key)) node.caption = 'Already on this branch';
    else {
      const calls = graph.calls[key] || [];
      node.count = calls.length;
      if (expanded.has(node.id)) attachCalls(node, path, calls);
    }
    return node;
  }

  function attachCalls(node, path, calls) {
    let group = calls;
    if (calls.length > (compact ? 3 : 4)) {
      const size = compact ? 2 : 4;
      const page = Math.min(pages[node.id] || 0, Math.ceil(calls.length / size) - 1);
      const start = page * size;
      group = calls.slice(start, start + size);
      node.page = {index: page, previous: start > 0, next: start + size < calls.length,
        label: (start + 1) + '–' + (start + group.length) + ' of ' + calls.length};
    }
    node.children = group.map(key => callTopic(key, path));
  }

  function entryEdges(edges) {
    const entries = edges.filter(edge => ['implemented by', 'defined in', 'uses'].includes(edge.relation));
    return entries.length ? entries : edges.filter(edge => edge.relation === 'explained by' && graph.calls[edge.to]);
  }

  function addReferences(hub, edges, entries) {
    for (const edge of edges) {
      if (entries.includes(edge) || edge.relation === 'calls') continue;
      const node = topic(edge.to, edge.relation);
      node.source = edge.to;
      hub.children.push(node);
    }
    const peers = [
      ...edges.filter(edge => edge.relation === 'calls').map(edge => edge.to),
      ...(incomingEdges.get(current) || []).map(edge => edge.from),
    ];
    for (const key of new Set(peers)) {
      if (graph.nodes[key].kind === 'Feature') hub.children.push(topic(key, 'Connected feature'));
    }
  }

  function mapTopics() {
    const hub = topic(current, current ? 'Feature' : 'Project');
    if (!current) {
      hub.children = graph.topics.map(key => topic(key, ''));
      return hub;
    }
    const edges = outgoingEdges.get(current) || [];
    const entries = entryEdges(edges);
    if (entries.length === 1) {
      hub.source = entries[0].to;
      attachCalls(hub, [hub.source], graph.calls[hub.source] || []);
    } else hub.children = entries.map(edge => callTopic(edge.to, []));
    addReferences(hub, edges, entries);
    return hub;
  }

  function measure(node) {
    node.span = Math.max(1, node.children.reduce((sum, child) => sum + measure(child), 0));
    return node.span;
  }

  function position(node, depth, across, parent, sign) {
    const along = sign * depth * (compact ? 118 : 244);
    node.x = compact ? across * 162 : along;
    node.y = compact ? along : across * 96;
    node.parent = parent;
    points.set(node.id, node);
    distribute(node.children, across, (child, at) => {
      child.color = node.color;
      position(child, depth + 1, at, node, sign);
    });
  }

  function distribute(children, center, place) {
    let offset = center - children.reduce((sum, child) => sum + child.span, 0) / 2;
    for (const child of children) {
      place(child, offset + child.span / 2);
      offset += child.span;
    }
  }

  function arrange(hub) {
    points = new Map([[hub.id, hub]]);
    hub.x = hub.y = 0;
    measure(hub);
    const sides = [[], []];
    const spans = [0, 0];
    hub.children.forEach((node, i) => {
      node.color = palette[i % palette.length];
      const side = compact ? Number(spans[1] < spans[0]) : i % 2;
      sides[side].push(node);
      spans[side] += node.span;
    });
    sides.forEach((side, i) => {
      const sign = i ? -1 : 1;
      distribute(side, 0, (node, across) => position(node, 1, across, hub, sign));
      if (compact && !current && side.length > 2) {
        side.forEach((node, index) => {
          node.x = (index % 2 ? 1 : -1) * 81;
          node.y = sign * (103 + Math.floor(index / 2) * 89);
        });
      }
    });
  }

  function sourceLink(point) {
    const node = graph.nodes[point.source];
    const link = document.createElement('a');
    const url = new URL(node.url, location.href);
    url.searchParams.set('view', 'map');
    url.searchParams.set('feature', current);
    link.href = url.href;
    link.className = 'map-source';
    link.textContent = point.parent ? 'View code' : node.label;
    link.setAttribute('aria-label', 'View code for ' + node.label);
    link.title = 'Open ' + node.detail + ' · ' + node.label;
    link.onclick = () => remember({...camera, dimensions, source: point.id});
    return link;
  }

  function redrawBranch(id, selector) {
    remember();
    paint();
    const node = points.get(id);
    fit();
    if (camera.scale < .78) {
      const neighbors = node.children.length ? node.children.slice(0, 2) : [node.parent];
      frame([node.parent, node, ...neighbors].filter(Boolean));
    }
    const focus = node.element.querySelector(selector) || node.element.querySelector('button:not(:disabled), a');
    focus?.focus({preventScroll: true});
  }

  function toggleBranch(node) {
    if (expanded.has(node.id)) expanded.delete(node.id);
    else expanded.add(node.id);
    redrawBranch(node.id, 'button.map-label');
  }

  function pager(node) {
    const controls = document.createElement('div');
    controls.className = 'map-pager';
    const range = document.createElement('span');
    range.textContent = node.page.label;
    range.setAttribute('aria-live', 'polite');
    function turn(step, name, enabled) {
      const button = document.createElement('button');
      button.type = 'button';
      button.disabled = !enabled;
      button.dataset.page = name;
      button.textContent = step < 0 ? '‹' : '›';
      button.setAttribute('aria-label', name + ' calls from ' + node.label);
      button.onclick = () => {
        pages[node.id] = node.page.index + step;
        redrawBranch(node.id, '[data-page=' + name + ']:enabled');
      };
      return button;
    }
    controls.append(turn(-1, 'Previous', node.page.previous), range, turn(1, 'Next', node.page.next));
    return controls;
  }

  function topicLabel(node) {
    const isFeature = graph.nodes[node.key]?.kind === 'Feature' && node.parent;
    const interactive = isFeature || node.count;
    const el = document.createElement(interactive ? 'button' : 'strong');
    el.className = 'map-label';
    el.textContent = node.label;
    if (interactive) {
      el.type = 'button';
      el.setAttribute('aria-label', node.label);
      el.onclick = isFeature ? () => focusTopic(node.key) : () => toggleBranch(node);
    }
    if (node.count) {
      el.setAttribute('aria-expanded', String(expanded.has(node.id)));
      el.setAttribute('aria-description', node.count + (node.count === 1 ? ' called function' : ' called functions'));
      const count = document.createElement('span');
      count.className = 'map-count';
      count.textContent = node.count + (node.count === 1 ? ' call' : ' calls');
      el.append(count);
    }
    return el;
  }

  function nodeElement(node) {
    const el = document.createElement('div');
    el.className = 'atlas-node';
    el.dataset.point = node.id;
    el.dataset.kind = graph.nodes[node.key].kind;
    el.dataset.center = String(!node.parent);
    el.style.left = node.x + 'px';
    el.style.top = node.y + 'px';
    if (node.color) el.style.setProperty('--branch', node.color);
    const caption = document.createElement('span');
    caption.className = 'atlas-kind';
    caption.textContent = node.caption || '';
    if (node.caption) el.append(caption);
    el.append(topicLabel(node));
    if (node.source) el.append(sourceLink(node));
    if (node.page) el.append(pager(node));
    return el;
  }

  function port(node, side) {
    return compact ? [node.x, node.y + side * node.height / 2] : [node.x + side * node.width / 2, node.y];
  }

  function drawBranch(node) {
    const parent = node.parent;
    const sign = Math.sign(compact ? node.y - parent.y : node.x - parent.x);
    const [ax, ay] = port(parent, sign);
    const [bx, by] = port(node, -sign);
    const mx = (ax + bx) / 2, my = (ay + by) / 2;
    const handles = compact ? [ax, my, bx, my] : [mx, ay, mx, by];
    const line = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    line.setAttribute('d', ['M', ax, ay, 'C', ...handles, bx, by].join(' '));
    if (compact && !current && Math.abs(node.y) > 150) {
      const end = node.x - Math.sign(node.x) * node.width / 2;
      line.setAttribute('d', ['M', ax, ay, 'V', node.y - sign * 14, 'Q', ax, node.y, end, node.y].join(' '));
    }
    line.style.stroke = node.color;
    line.classList.add(parent.parent ? 'twig' : 'limb');
    node.line = line;
    wires.append(line);
  }

  function paint() {
    trace(null);
    arrange(mapTopics());
    const container = plane.querySelector('.atlas-nodes');
    const nodes = [...points.values()];
    container.replaceChildren(...nodes.map(node => {
      node.element = nodeElement(node);
      return node.element;
    }));
    wires.replaceChildren();
    for (const node of nodes) {
      node.width = node.element.offsetWidth;
      node.height = node.element.offsetHeight;
      if (node.parent) drawBranch(node);
    }
  }

  function applyCamera() {
    const percent = Math.round(camera.scale * 100) + '%';
    if (zoomLevel.textContent !== percent) zoomLevel.textContent = percent;
    plane.style.transform = 'translate(' + camera.x + 'px,' + camera.y + 'px) scale(' + camera.scale + ')';
  }

  function frame(nodes, minimum = 0) {
    const left = Math.min(...nodes.map(p => p.x - p.width / 2));
    const right = Math.max(...nodes.map(p => p.x + p.width / 2));
    const top = Math.min(...nodes.map(p => p.y - p.height / 2));
    const bottom = Math.max(...nodes.map(p => p.y + p.height / 2));
    camera.scale = Math.max(minimum, Math.min(1.14, (viewport.clientWidth - 28) / (right - left),
      (viewport.clientHeight - 36) / (bottom - top)));
    camera.x = viewport.clientWidth / 2 - (left + right) / 2 * camera.scale;
    camera.y = viewport.clientHeight / 2 - (top + bottom) / 2 * camera.scale;
    applyCamera();
  }

  function fit() { frame([...points.values()]); }

  function zoom(factor, x = viewport.clientWidth / 2, y = viewport.clientHeight / 2) {
    const next = Math.max(.18, Math.min(3, camera.scale * factor));
    const ratio = next / camera.scale;
    camera.x = x - (x - camera.x) * ratio;
    camera.y = y - (y - camera.y) * ratio;
    camera.scale = next;
    applyCamera();
  }

  function render() {
    current = activeTopic();
    picker.value = current;
    back.hidden = walkthrough.hidden = !current;
    atlas.dataset.selected = String(Boolean(current));
    walkthrough.href = graph.nodes[current].url || '?';
    compact = viewport.clientWidth < 680;
    viewport.dataset.compact = String(compact);
    dimensions = viewport.clientWidth + 'x' + viewport.clientHeight;
    const saved = readState();
    expanded = new Set(saved.expanded);
    pages = saved.pages || {};
    paint();
    hint = current ? 'Explore a branch or read the walkthrough' : 'Choose a feature to explore';
    legend.textContent = hint;
    if (saved.view?.dimensions === dimensions) {
      const {x, y, scale} = saved.view;
      Object.assign(camera, {x, y, scale});
      applyCamera();
    } else frame([...points.values()], .8);
  }
  function trace(element) {
    const item = element?.closest?.('.atlas-node');
    let node = item && points.get(item.dataset.point);
    if (node === traced[0]) return;
    for (const old of traced) {
      old.element.classList.remove('on-path');
      old.line?.classList.remove('on-path');
    }
    traced = [];
    viewport.classList.toggle('tracing', Boolean(node?.parent));
    while (node) {
      traced.push(node);
      node.element.classList.add('on-path');
      node.line?.classList.add('on-path');
      node = node.parent;
    }
    const path = traced.map(point => point.label).reverse();
    legend.textContent = path.length > 1 ? (compact ? path.slice(-2) : path).join(' › ') : hint;
    legend.title = path.length > 1 ? path.join(' › ') : '';
  }

  function expandedLayout(open) {
    document.body.classList.toggle('map-expanded', open);
    expand.textContent = open ? 'Exit' : 'Expand';
    expand.setAttribute('aria-label', open ? 'Exit expanded map' : 'Expand map');
    expand.title = open ? 'Exit expanded map (Esc)' : 'Expand map';
  }

  function toggleMapSize() {
    const open = !document.body.classList.contains('map-expanded');
    const previous = viewport.getBoundingClientRect();
    if (open) pageScroll = window.scrollY;
    expandedLayout(open);
    if (compact !== (viewport.clientWidth < 680)) render();
    else {
      dimensions = viewport.clientWidth + 'x' + viewport.clientHeight;
      pan((viewport.clientWidth - previous.width) / 2, (viewport.clientHeight - previous.height) / 2);
    }
    remember({...camera, dimensions});
    expand.focus({preventScroll: true});
    if (!open) window.scrollTo(0, pageScroll);
  }

  function pan(dx, dy) {
    camera.x += dx;
    camera.y += dy;
    applyCamera();
  }

  const contacts = new Map();
  let moved = false;
  function gesture() {
    const [first, second = first] = contacts.values();
    return {x: (first.x + second.x) / 2, y: (first.y + second.y) / 2,
      span: Math.hypot(first.x - second.x, first.y - second.y)};
  }
  viewport.addEventListener('pointerdown', event => {
    if (event.button !== 0 || contacts.size >= 2) return;
    moved = contacts.size > 0;
    const target = event.target.closest('a, button') || viewport;
    target.setPointerCapture(event.pointerId);
    contacts.set(event.pointerId, {x: event.clientX, y: event.clientY});
  });
  viewport.addEventListener('pointermove', event => {
    if (!contacts.has(event.pointerId)) return;
    const before = gesture();
    if (!moved && Math.hypot(event.clientX - before.x, event.clientY - before.y) < 4) return;
    moved = true;
    contacts.set(event.pointerId, {x: event.clientX, y: event.clientY});
    const after = gesture();
    if (before.span && after.span) {
      const box = viewport.getBoundingClientRect();
      zoom(after.span / before.span, before.x - box.left, before.y - box.top);
    }
    pan(after.x - before.x, after.y - before.y);
  });
  viewport.addEventListener('lostpointercapture', event => contacts.delete(event.pointerId));
  viewport.addEventListener('click', event => {
    if (moved && event.detail) {
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);
  viewport.addEventListener('wheel', event => {
    if (!event.ctrlKey && !event.metaKey && !document.body.classList.contains('map-expanded')) return;
    event.preventDefault();
    const box = viewport.getBoundingClientRect();
    zoom(event.deltaY < 0 ? 1.12 : 1 / 1.12, event.clientX - box.left, event.clientY - box.top);
  }, {passive: false});
  plane.addEventListener('pointerover', event => trace(event.target));
  plane.addEventListener('pointerout', event => trace(event.relatedTarget?.closest?.('.atlas-node') || document.activeElement));
  viewport.addEventListener('focusout', event => trace(event.relatedTarget));
  viewport.addEventListener('focusin', event => {
    trace(event.target);
    const el = event.target.closest('.atlas-node');
    if (!el) return;
    const node = el.getBoundingClientRect(), box = viewport.getBoundingClientRect();
    const dx = Math.max(0, box.left - node.left) - Math.max(0, node.right - box.right);
    const dy = Math.max(0, box.top - node.top) - Math.max(0, node.bottom - box.bottom);
    if (dx || dy) pan(dx, dy);
  });
  viewport.addEventListener('keydown', event => {
    const directions = {ArrowLeft: [45, 0], ArrowRight: [-45, 0], ArrowUp: [0, 45], ArrowDown: [0, -45]};
    if (directions[event.key]) { event.preventDefault(); pan(...directions[event.key]); }
    if (event.key === '+') zoom(1.25);
    if (event.key === '-') zoom(.8);
    if (event.key === '0') fit();
  });
  picker.onchange = () => focusTopic(picker.value);
  for (const id of graph.topics) picker.add(new Option(graph.nodes[id].label, id));
  atlas.querySelector('[aria-label="Zoom in"]').onclick = () => zoom(1.25);
  atlas.querySelector('[aria-label="Zoom out"]').onclick = () => zoom(.8);
  atlas.querySelector('[aria-label="Fit map"]').onclick = fit;
  back.onclick = () => focusTopic('');
  expand.onclick = toggleMapSize;
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && document.body.classList.contains('map-expanded')) toggleMapSize();
  });
  current = activeTopic();
  const saved = readState();
  expandedLayout(Boolean(saved.full));
  atlas.hidden = false;
  map.querySelector('.atlas-index').hidden = true;
  window.addEventListener('hashchange', () => { render(); viewport.focus({preventScroll: true}); });
  new ResizeObserver(() => {
    if (dimensions !== viewport.clientWidth + 'x' + viewport.clientHeight) render();
  }).observe(viewport);
  render();
  if (saved.view?.source !== undefined) {
    points.get(saved.view.source)?.element.querySelector('.map-source')?.focus({preventScroll: true});
    remember({...camera, dimensions});
  }
}
