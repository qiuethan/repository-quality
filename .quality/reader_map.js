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
  const detail = atlas.querySelector('.atlas-detail');
  const camera = {x: 0, y: 0, scale: 1};
  let current = '';
  let points = new Map();

  function activeTopic() {
    const id = new URLSearchParams(location.hash.slice(1)).get('map');
    return graph.topics.includes(id) ? id : '';
  }

  function focusTopic(id) {
    if (id === current) return;
    location.hash = id ? 'map=' + encodeURIComponent(id) : 'walkthroughs';
  }

  function neighborhood(id) {
    if (!id) return graph.topics;
    const connected = [...(outgoingEdges.get(id) || []), ...(incomingEdges.get(id) || []).filter(e => e.from)];
    return [...new Set(connected.map(edge => edge.from === id ? edge.to : edge.from))];
  }

  function layout(id, compact) {
    const positions = new Map([[id, {x: 0, y: 0, context: id}]]);
    const nearby = neighborhood(id);
    const sides = [nearby.filter((_, n) => n % 2 === 0), nearby.filter((_, n) => n % 2)];
    sides.forEach((nodes, side) => {
      const sign = side ? -1 : 1;
      nodes.forEach((key, i) => {
        const row = i - (nodes.length - 1) / 2;
        const x = compact ? (nodes.length === 1 ? 0 : (i % 2 ? 99 : -99)) : sign * 295;
        const y = compact ? sign * (98 + Math.floor(i / 2) * 86) : row * 118;
        positions.set(key, {x, y, context: id});
      });
    });
    return positions;
  }

  function relationToCenter(key) {
    const outgoing = outgoingEdges.get(current)?.find(edge => edge.to === key);
    if (outgoing) return outgoing.relation;
    const incoming = incomingEdges.get(current)?.find(edge => edge.from === key);
    if (incoming?.relation === 'calls') return 'calls this feature';
    return '';
  }

  function sourceURL(node, context) {
    const url = new URL(node.url, location.href);
    url.searchParams.set('view', current ? 'map' : 'map-overview');
    if (context) url.searchParams.set('feature', context);
    return url.href;
  }

  const tree = atlas.querySelector('.implementation');
  let toggled = new Set();

  function branchStorage() {
    return 'implementation:' + location.pathname + '#' + current;
  }

  function restoreBranches() {
    try { return new Set(JSON.parse(sessionStorage.getItem(branchStorage()) || '[]')); }
    catch { return new Set(); }
  }

  function sourceLink(node) {
    const link = document.createElement('a');
    link.href = sourceURL(node, current);
    link.textContent = node.label;
    link.title = node.detail + ' · ' + node.label;
    return link;
  }

  function branchControl(row, children, path, initiallyOpen) {
    const button = document.createElement('button');
    button.type = 'button';
    const list = document.createElement('ul');
    list.className = 'call-tree';
    row.parentElement.append(list);
    const storageKey = JSON.stringify(path);
    function show(open) {
      button.setAttribute('aria-expanded', String(open));
      list.hidden = !open;
      if (open && !list.childElementCount) {
        for (const child of children) list.append(branch(child, path, false));
      }
    }
    button.onclick = () => {
      if (toggled.has(storageKey)) toggled.delete(storageKey);
      else toggled.add(storageKey);
      show(list.hidden);
      try { sessionStorage.setItem(branchStorage(), JSON.stringify([...toggled])); }
      catch { /* Branches still open when storage is unavailable. */ }
    };
    show(initiallyOpen !== toggled.has(storageKey));
    return button;
  }

  function branch(key, ancestors, initiallyOpen) {
    const node = graph.nodes[key];
    const item = document.createElement('li');
    const row = document.createElement('div');
    row.className = 'call-row';
    item.append(row);
    const recursive = ancestors.includes(key);
    const children = graph.calls[key] || [];
    const canExpand = children.length > 0 && !recursive;
    const name = canExpand ? branchControl(row, children, [...ancestors, key], initiallyOpen)
      : document.createElement('span');
    name.className = 'call-name';
    name.textContent = node.title || node.label;
    row.append(name);
    if (canExpand || recursive) {
      const count = document.createElement('small');
      count.textContent = recursive ? 'Already on this branch' : children.length + (children.length === 1 ? ' call' : ' calls');
      row.append(count);
    }
    const link = sourceLink(node);
    link.className = 'call-source';
    row.append(link);
    return item;
  }

  function treeRoots(edges) {
    const entries = edges.filter(edge => ['implemented by', 'defined in', 'uses'].includes(edge.relation));
    if (entries.length) return entries;
    return edges.filter(edge => edge.relation === 'explained by' && graph.calls[edge.to]);
  }

  function relatedFeatures(container) {
    const peers = neighborhood(current).filter(key => graph.nodes[key].kind === 'Feature');
    if (!peers.length) return;
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = 'Connected features';
    const list = document.createElement('ul');
    for (const key of peers) {
      const link = document.createElement('a');
      link.href = '#map=' + encodeURIComponent(key);
      link.textContent = graph.nodes[key].label;
      const item = document.createElement('li');
      item.append(link);
      list.append(item);
    }
    details.append(summary, list);
    container.append(details);
  }

  function renderTree(roots, edges) {
    toggled = restoreBranches();
    tree.firstElementChild.textContent = roots[0].relation === 'explained by' ? 'Referenced code' : 'Implementation';
    tree.querySelector('h2').textContent = graph.nodes[current].label;
    tree.querySelector('ul').replaceChildren(...roots.map(edge => branch(edge.to, [], roots.length === 1)));
    const evidence = tree.querySelector('.tree-evidence');
    evidence.replaceChildren();
    for (const edge of edges.filter(edge => ['tested by', 'explained by'].includes(edge.relation) && !roots.includes(edge))) {
      const line = document.createElement('p');
      line.append(edge.relation === 'tested by' ? 'Tested by ' : 'Explained by ', sourceLink(graph.nodes[edge.to]));
      evidence.append(line);
    }
    relatedFeatures(evidence);
  }

  function nodeElement(key, point, compact) {
    const node = graph.nodes[key];
    const source = Boolean(node.detail);
    const center = key === current;
    const el = document.createElement(center ? 'div' : source ? 'a' : 'button');
    el.className = 'atlas-node';
    el.dataset.kind = node.kind;
    el.dataset.center = String(center);
    el.style.left = point.x + 'px';
    el.style.top = point.y + 'px';
    el.title = [node.label, node.detail].filter(Boolean).join(' · ');
    if (!center) el.setAttribute('aria-label', node.label);
    if (source) el.href = sourceURL(node, point.context);
    if (!source && !center) el.onclick = () => focusTopic(key);
    fillNode(el, node, key, compact);
    return el;
  }

  function fillNode(el, node, key, compact) {
    const caption = document.createElement('span');
    caption.className = 'atlas-kind';
    const relation = current && key !== current ? relationToCenter(key) : '';
    caption.textContent = compact && relation ? relation + ' · ' + node.kind : node.kind;
    el.setAttribute('aria-description', [relation, node.detail].filter(Boolean).join(' · '));
    const label = document.createElement('strong');
    label.textContent = node.label;
    el.append(caption, label);
    if (node.detail && !compact) {
      const file = document.createElement('small');
      file.textContent = node.detail.split('/').pop();
      el.append(file);
    }
  }

  function svgElement(tag, attrs) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, String(value));
    return el;
  }

  function edgePath(a, b, compact) {
    const vertical = compact && a.y !== b.y;
    const direction = Math.sign(vertical ? b.y - a.y : b.x - a.x);
    const x1 = a.x + (vertical ? 0 : direction * a.width / 2);
    const x2 = b.x - (vertical ? 0 : direction * b.width / 2);
    const y1 = a.y + (vertical ? direction * a.height / 2 : 0);
    const y2 = b.y - (vertical ? direction * b.height / 2 : 0);
    const midX = (x1 + x2) / 2, midY = (y1 + y2) / 2;
    const bends = vertical ? [x1, midY, x2, midY] : [midX, y1, midX, y2];
    return {d: 'M ' + [x1, y1, 'C', ...bends, x2, y2].join(' '), midX, midY};
  }

  function mobileSpoke(a, b, outgoing) {
    const hub = outgoing ? a : b, other = outgoing ? b : a;
    if (other.x === hub.x) return edgePath(a, b, true);
    const sign = Math.sign(other.y - hub.y);
    const start = [hub.x, hub.y + sign * hub.height / 2];
    const bend = [hub.x, other.y];
    const end = [other.x - Math.sign(other.x - hub.x) * other.width / 2, other.y];
    const turn = [hub.x, other.y - sign * 12];
    const d = outgoing ? ['M', ...start, 'L', ...turn, 'Q', ...bend, ...end]
      : ['M', ...end, 'Q', ...bend, ...turn, 'L', ...start];
    return {d: d.join(' ')};
  }

  function wire(edge, compact) {
    const a = points.get(edge.from), b = points.get(edge.to);
    if (!a || !b) return;
    const curve = compact ? mobileSpoke(a, b, edge.from === current) : edgePath(a, b, false);
    const path = svgElement('path', {d: curve.d, class: edge.from ? 'evidence-line' : 'project-line'});
    if (edge.from) path.setAttribute('marker-end', 'url(#map-arrow)');
    wires.append(path);
    if (edge.from && !compact) {
      const label = svgElement('text', {x: curve.midX, y: curve.midY - 5, 'text-anchor': 'middle'});
      label.textContent = edge.relation;
      wires.append(label);
    }
  }

  function drawEdges(compact) {
    const arrow = svgElement('marker', {id: 'map-arrow', viewBox: '0 0 8 8', markerWidth: 5,
      markerHeight: 5, refX: 8, refY: 4, orient: 'auto'});
    arrow.append(svgElement('polygon', {points: '0,0 8,4 0,8', fill: '#617d83'}));
    wires.replaceChildren(arrow);
    for (const edge of graph.edges) {
      if (edge.from === current || edge.to === current) wire(edge, compact);
    }
  }

  function applyCamera() {
    plane.style.transform = 'translate(' + camera.x + 'px,' + camera.y + 'px) scale(' + camera.scale + ')';
  }

  function fit() {
    const all = [...points.values()];
    const left = Math.min(...all.map(p => p.x - p.width / 2));
    const right = Math.max(...all.map(p => p.x + p.width / 2));
    const top = Math.min(...all.map(p => p.y - p.height / 2));
    const bottom = Math.max(...all.map(p => p.y + p.height / 2));
    camera.scale = Math.min(1.12, (viewport.clientWidth - 24) / (right - left),
      (viewport.clientHeight - 36) / (bottom - top));
    camera.x = viewport.clientWidth / 2 - (left + right) / 2 * camera.scale;
    camera.y = viewport.clientHeight / 2 - (top + bottom) / 2 * camera.scale;
    applyCamera();
  }

  function zoom(factor, x = viewport.clientWidth / 2, y = viewport.clientHeight / 2) {
    const next = Math.max(.25, Math.min(3, camera.scale * factor));
    const ratio = next / camera.scale;
    camera.x = x - (x - camera.x) * ratio;
    camera.y = y - (y - camera.y) * ratio;
    camera.scale = next;
    applyCamera();
  }

  function render() {
    const previous = current;
    current = activeTopic();
    picker.value = current;
    detail.hidden = !current;
    detail.querySelector('strong').textContent = graph.nodes[current].label;
    detail.querySelector('a').href = graph.nodes[current].url || '?';
    const edges = outgoingEdges.get(current) || [];
    const roots = treeRoots(edges);
    if (roots.length && (tree.hidden || previous !== current)) renderTree(roots, edges);
    tree.hidden = !roots.length;
    viewport.hidden = !tree.hidden;
    atlas.querySelector('.atlas-bar').hidden = viewport.hidden;
    if (viewport.hidden) return;
    const compact = viewport.clientWidth < 680;
    points = layout(current, compact);
    const container = plane.querySelector('.atlas-nodes');
    container.replaceChildren();
    for (const [key, point] of points) {
      const element = nodeElement(key, point, compact);
      container.append(element);
      point.width = element.offsetWidth;
      point.height = element.offsetHeight;
    }
    drawEdges(compact);
    fit();
    if (camera.scale < .82) zoom(.82 / camera.scale);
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
    event.preventDefault();
    const box = viewport.getBoundingClientRect();
    zoom(event.deltaY < 0 ? 1.12 : 1 / 1.12, event.clientX - box.left, event.clientY - box.top);
  }, {passive: false});
  viewport.addEventListener('focusin', event => {
    if (!event.target.matches('.atlas-node')) return;
    const node = event.target.getBoundingClientRect(), box = viewport.getBoundingClientRect();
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
  detail.querySelector('button').onclick = () => focusTopic('');
  atlas.querySelector('.atlas-legend').textContent = 'Drag to pan · Select a feature to explore';
  atlas.hidden = false;
  map.querySelector('.atlas-index').hidden = true;
  window.addEventListener('hashchange', () => { render(); (tree.hidden ? viewport : tree).focus({preventScroll: true}); });
  new ResizeObserver(render).observe(viewport);
  render();
}
