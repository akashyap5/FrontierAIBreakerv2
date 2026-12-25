// The board viewer in the Board tab: a list of a hand-in's problems beside its copper layers. Choosing a problem zooms
// every layer to it, boxes it and shows the original routing at the same spot. Data comes from /api/board.
// Uses element() from dashboard.html.

const SVG_NAMESPACE = "http://www.w3.org/2000/svg";
const MIN_VIEW_MM = 12, AROUND_PROBLEM_MM = 9, AROUND_TRACK_MM = 3;    // how much board is shown around a problem
const CLOSEST_VIEW_MM = 1.5, ZOOM_IN = 0.6, ZOOM_OUT = 1.65, WHEEL_ZOOM_RATE = 0.008;
const FILL_NAMES_SHOWN = 3;
const FLY_MS = 450, DRAG_STARTS_PX = 5;
const MIN_BOX_PX = 26, TAG_PX = 20, TAG_STEP_PX = 22, LABEL_CHAR_PX = 7.3;
const MARK_COLOR = "#ff4d4d", TRACK_COLOR = "#ff9f43", OTHER_COLOR = "#58a6ff", PLANE_COLOR = "#8b98a5", COPPER_COLOR = "#d9b400", GROUND_COLOR = "#3f7fc4", TARGET_COLOR = "#ffd400";
const NARROWEST_STAGE = 1.05, WIDEST_STAGE = 1.9;                       // width / height of the layer pictures
const EXPLANATION_LABEL = /^(What is wrong|Why it matters|Compared with the original|Fair fail):\s*/;

/** An SVG element with attributes and children. */
function svgElement(tag, attributes, ...children) {
  const node = document.createElementNS(SVG_NAMESPACE, tag);
  for (const [name, value] of Object.entries(attributes || {})) node.setAttribute(name, value);
  node.append(...children);
  return node;
}
const pointsText = points => points.map(point => point.join()).join(" ");
const thickLine = (points, attributes) => svgElement("polyline", { points: pointsText(points), fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round", ...attributes });

class BoardViewer {
  /** runId: an outside run or a regraded board; layerPlotUrl(layer): its full KiCad plot or null; openChat(problem, explanation): follow-up chat. */
  constructor(runId, layerPlotUrl, openChat) {
    Object.assign(this, { runId, layerPlotUrl, openChat, data: null, chosen: null, view: null, isWide: false, isShowingAll: false, rows: {}, layers: [], explaining: new Set(), explainErrors: {} });
    this.root = element("div", { class: "bviewer" }, element("div", { class: "hint" }, "Reading the board and measuring its failing checks. The first time takes up to a minute…"));
    this.ready = this.load();
  }
  async load() {
    const response = await fetch("/api/board?run=" + encodeURIComponent(this.runId));
    const reply = await response.json();
    if (!response.ok) throw new Error(reply.error || "the board could not be read");
    this.data = reply;
    this.build();
  }

  // ---- building the page part ------------------------------------------------------------------------------
  build() {
    const button = (label, onClick, attributes) => element("button", { type: "button", ...attributes, on: { click: onClick } }, label);
    this.wholeButton = button("Zoom out to whole board", () => this.toggleWhole());
    this.originalButton = button("Hide original", () => this.toggleOriginal());
    this.list = element("div", { class: "bv-list" });
    this.allButton = button("", () => this.toggleAllLayers());
    this.looseNote = element("div", { class: "bv-note" });
    this.layerColumn = element("div", {});
    this.placeLayers();
    const { failed_count: failed, problems } = this.data;
    this.root.replaceChildren(element("div", { class: "bv-bar" }, element("span", { class: "bv-sum" }, `${failed} failed check${failed === 1 ? "" : "s"}, ${problems.length} problem${problems.length === 1 ? "" : "s"}. Click one to zoom to it.`),
      this.allButton, this.wholeButton, button("−", () => this.zoom(ZOOM_OUT), { "aria-label": "Zoom out" }), button("+", () => this.zoom(ZOOM_IN), { "aria-label": "Zoom in" }), this.data.boards.original ? this.originalButton : null),
      element("div", { class: "bv-main" }, this.list, this.layerColumn));
    this.layerColumn.classList.toggle("bv-solo", !this.data.boards.original);
    this.choose(null);
  }
  /** Stack the layers' rows: every copper layer, or only those with a problem (each row is made on first use). */
  placeLayers() {
    const { layers: problemLayers, all_layers: allLayers } = this.data, shown = this.isShowingAll || !problemLayers.length ? allLayers : problemLayers;
    this.layers = shown.map(layer => this.rows[layer] = this.rows[layer] || this.layerRow(layer));
    this.layerColumn.replaceChildren(...this.layers.map(row => row.root), this.looseNote);
    this.allButton.textContent = this.isShowingAll ? "Only layers with problems" : `Show all ${allLayers.length} layers`;
    this.allButton.hidden = !problemLayers.length || problemLayers.length === allLayers.length;
  }
  /** Show or hide the layers without problems, staying at the same place on the board. */
  toggleAllLayers() {
    this.isShowingAll = !this.isShowingAll;
    this.placeLayers(); this.markChosen(); this.setView(this.view);
  }
  /** What else is on a layer: its problems, and its copper areas, which the pictures leave out. */
  layerFacts(layer) {
    const count = this.data.problems.filter(problem => problem.layer === layer).length, fills = this.data.fill_nets[layer] || [];
    const fillNames = fills.slice(0, FILL_NAMES_SHOWN).join(", ") + (fills.length > FILL_NAMES_SHOWN ? " and more" : "");
    return (count ? `${count} problem${count === 1 ? "" : "s"}` : "no problems") + (fills.length ? ` · copper areas not drawn: ${fillNames}` : "");
  }
  layerRow(layer) {
    const plotUrl = this.layerPlotUrl(layer);
    const row = { layer, submitted: this.panel("submitted", layer), original: this.panel("original", layer), caption: element("div", { class: "bv-caption" }), note: element("div", { class: "bv-note" }) };
    row.overlay = element("button", { type: "button", class: "bv-overlay", on: { click: () => this.toggleWhole() } });
    row.submitted.stage.append(row.overlay);
    row.root = element("div", { class: "bv-layer" }, element("div", { class: "bv-layerhead" }, element("b", {}, layer), element("span", {}, this.layerFacts(layer)),
        plotUrl ? element("a", { href: plotUrl, target: "_blank" }, "KiCad plot") : null),
      element("div", { class: "bv-pair" }, element("div", {}, element("div", { class: "bv-caption" }, "Hand-in"), row.submitted.stage), element("div", { class: "bv-original" }, row.caption, row.original.stage)), row.note);
    return row;
  }
  /** One picture of one board: other copper, target nets and problem marks on top of each other. */
  panel(board, layer) {
    const panel = { board, back: svgElement("g"), nets: svgElement("g"), marks: svgElement("g") };
    panel.svg = svgElement("svg", {}, panel.back, panel.nets, panel.marks);
    panel.stage = element("div", { class: "bv-stage" }, panel.svg);
    panel.stage.style.aspectRatio = this.stageShape();
    this.drawCopper(panel, layer);
    this.listenForDrag(panel);
    return panel;
  }
  drawCopper(panel, layer) {
    const board = this.data.boards[panel.board], copper = board && board.layers[layer] || { nets: [], lines: {}, pads: "" };
    panel.layer = layer;
    panel.back.replaceChildren(svgElement("path", { d: this.data.outline, class: "bv-edge" }), ...Object.entries(copper.lines).map(([widthMm, path]) => svgElement("path", { d: path, class: "bv-lines", "stroke-width": widthMm })),
      svgElement("path", { d: copper.pads, class: "bv-pads" }));
    const tracks = copper.nets.map(track => this.netShape("polyline", track.net, { points: pointsText(track.points), "stroke-width": track.width_mm }));
    const vias = (board ? board.vias : []).map(via => this.netShape("circle", via.net, { cx: via.centre[0], cy: via.centre[1], r: via.diameter_mm / 3, "stroke-width": via.diameter_mm / 3 }));
    panel.nets.replaceChildren(...tracks, ...vias);
  }
  netShape(tag, net, attributes) {
    const shape = svgElement(tag, { ...attributes, class: "bv-net" }, svgElement("title", {}, net));
    shape.dataset.net = net;
    return shape;
  }

  // ---- the camera ------------------------------------------------------------------------------------------
  stageShape() {
    const [left, top, right, bottom] = this.data.route_box;
    return Math.max(NARROWEST_STAGE, Math.min(WIDEST_STAGE, (right - left) / (bottom - top)));
  }
  /** A view [x, y, width, height] in the pictures' shape that holds a box. */
  viewAround([left, top, right, bottom]) {
    const shape = this.stageShape(), widthMm = Math.max(right - left, (bottom - top) * shape), heightMm = widthMm / shape;
    return [(left + right - widthMm) / 2, (top + bottom - heightMm) / 2, widthMm, heightMm];
  }
  viewOfProblem(problem) {
    const [left, top, right, bottom] = problem.box, aroundMm = problem.kind === "track" ? AROUND_TRACK_MM : AROUND_PROBLEM_MM;
    const halfWidthMm = Math.max(MIN_VIEW_MM, right - left + aroundMm) / 2, halfHeightMm = (bottom - top + aroundMm / this.stageShape()) / 2, x = (left + right) / 2, y = (top + bottom) / 2;
    return this.viewAround([x - halfWidthMm, y - halfHeightMm, x + halfWidthMm, y + halfHeightMm]);
  }
  setView(view) {
    this.view = view;
    for (const panel of this.panels()) { panel.svg.setAttribute("viewBox", view.join(" ")); this.drawMarks(panel); }
  }
  panels() { return this.layers.flatMap(row => [row.submitted, row.original]); }
  flyTo(target) {
    cancelAnimationFrame(this.animation);
    if (!this.view || document.hidden || matchMedia("(prefers-reduced-motion: reduce)").matches) return this.setView(target);
    const start = this.view.slice(), startedAt = performance.now();
    const step = now => {
      const share = Math.max(0, Math.min(1, (now - startedAt) / FLY_MS)), eased = share < .5 ? 2 * share * share : 1 - (2 - 2 * share) ** 2 / 2;
      this.setView(start.map((value, i) => value + (target[i] - value) * eased));
      if (share < 1) this.animation = requestAnimationFrame(step);
    };
    this.animation = requestAnimationFrame(step);
  }
  zoom(factor, atX = .5, atY = .5, isSmooth = true) {
    const widest = this.viewAround(this.data.board_box)[2] * 1.2, widthMm = Math.min(widest, Math.max(CLOSEST_VIEW_MM, this.view[2] * factor)), change = widthMm / this.view[2];
    const target = [this.view[0] + this.view[2] * (1 - change) * atX, this.view[1] + this.view[3] * (1 - change) * atY, widthMm, this.view[3] * change];
    isSmooth ? this.flyTo(target) : this.setView(target);
  }
  /** Show the whole board, keeping the chosen problem marked, or go back to that problem. */
  toggleWhole() {
    this.isWide = !this.isWide;
    this.showWholeButtons();
    this.flyTo(this.isWide ? this.viewAround(this.data.board_box) : this.homeView());
  }
  homeView() {
    const problem = this.data.problems[this.chosen];
    return problem && problem.box ? this.viewOfProblem(problem) : this.viewAround(this.data.route_box);
  }
  showWholeButtons() {
    const problem = this.data.problems[this.chosen], hasPlace = !!(problem && problem.box);
    this.wholeButton.textContent = !this.isWide ? "Zoom out to whole board" : hasPlace ? "Back to the problem" : "Back to the routing";
    for (const row of this.layers) { row.overlay.textContent = this.wholeButton.textContent; row.overlay.hidden = !hasPlace || row.layer !== problem.layer; }
  }
  listenForDrag(panel) {
    panel.svg.addEventListener("pointerdown", down => {
      const start = this.view.slice(); this.isDragging = false;
      const move = event => {
        if (Math.hypot(event.clientX - down.clientX, event.clientY - down.clientY) > DRAG_STARTS_PX) { this.isDragging = true; cancelAnimationFrame(this.animation); }
        const mmPerPx = start[2] / panel.svg.clientWidth;
        if (this.isDragging) this.setView([start[0] - (event.clientX - down.clientX) * mmPerPx, start[1] - (event.clientY - down.clientY) * mmPerPx, start[2], start[3]]);
      };
      const stop = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", stop); removeEventListener("pointercancel", stop); };
      addEventListener("pointermove", move); addEventListener("pointerup", stop); addEventListener("pointercancel", stop);
    });
    panel.svg.addEventListener("wheel", event => {         // plain scrolling still scrolls the page
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault(); cancelAnimationFrame(this.animation);
      const frame = panel.svg.getBoundingClientRect();
      this.zoom(Math.exp(event.deltaY * WHEEL_ZOOM_RATE), (event.clientX - frame.left) / frame.width, (event.clientY - frame.top) / frame.height, false);
    }, { passive: false });
  }

  // ---- marks on the pictures -------------------------------------------------------------------------------
  drawMarks(panel) {
    const mmPerPx = this.view[2] / (panel.svg.clientWidth || 500), problem = this.data.problems[this.chosen];
    panel.marks.replaceChildren();
    if (panel.board === "original") {
      const row = this.layers.find(one => one.original === panel);
      if (problem && problem.box && problem.kind !== "track" && row.layer === problem.layer) panel.marks.append(this.boxShape(problem.box, { fill: "none", stroke: "#fff", "stroke-width": 1.5 * mmPerPx, "stroke-dasharray": `${5 * mmPerPx} ${4 * mmPerPx}` }));
      return;
    }
    if (problem && problem.layer === panel.layer) panel.marks.append(...this.problemShapes(problem, mmPerPx));
    const usedTags = [];
    this.data.problems.forEach((one, i) => { if (one.layer === panel.layer && one.box) panel.marks.append(this.problemTag(one, i, mmPerPx, usedTags)); });
  }
  boxShape([left, top, right, bottom], attributes) { return svgElement("rect", { x: left, y: top, width: right - left, height: bottom - top, ...attributes }); }
  /** What a chosen problem draws under its box: the crossing tracks, the too-close stretch, the ground copper... */
  problemShapes(problem, mmPerPx) {
    const shapes = [], ownTracks = this.data.boards.submitted.layers[problem.layer].nets.filter(track => problem.nets.includes(track.net));
    if (problem.kind === "track") shapes.push(...ownTracks.map(track => thickLine(track.points, { stroke: TRACK_COLOR, "stroke-width": track.width_mm })));
    shapes.push(...(problem.ground || []).map(points => svgElement("polygon", { points: pointsText(points), fill: GROUND_COLOR, opacity: .4 })));
    if (problem.ground) shapes.push(...ownTracks.map(track => thickLine(track.points, { stroke: TARGET_COLOR, "stroke-width": track.width_mm })));
    shapes.push(...(problem.other_tracks || []).map(track => thickLine(track.points, { stroke: OTHER_COLOR, "stroke-width": track.width_mm, opacity: .8 })));
    shapes.push(...(problem.outlines || []).map(points => svgElement("polygon", { points: pointsText(points), fill: MARK_COLOR, stroke: MARK_COLOR, "stroke-width": 2 * mmPerPx, "stroke-linejoin": "round" })));
    const ownWidthMm = Math.min(...ownTracks.map(track => track.width_mm), 1);
    shapes.push(...(problem.stretches || []).map(points => thickLine(points, { stroke: MARK_COLOR, "stroke-width": ownWidthMm })));
    shapes.push(...(problem.bare || []).map(point => svgElement("circle", { cx: point[0], cy: point[1], r: .02, fill: MARK_COLOR })));
    if (problem.gap_line) shapes.push(thickLine(problem.gap_line, { stroke: "#fff", "stroke-width": 2.5 * mmPerPx }));
    return shapes;
  }
  /** A problem's numbered, clickable box (whole-track problems get only the number, on the track). */
  problemTag(problem, index, mmPerPx, usedTags) {
    const isChosen = index === this.chosen, isTrack = problem.kind === "track", color = isTrack ? TRACK_COLOR : MARK_COLOR;
    const [left, top, right, bottom] = isTrack ? [...problem.anchor, ...problem.anchor] : problem.box, minMm = isTrack ? 0 : MIN_BOX_PX * mmPerPx;
    const widthMm = Math.max(right - left, minMm), heightMm = Math.max(bottom - top, minMm), boxLeft = (left + right - widthMm) / 2, boxTop = (top + bottom - heightMm) / 2;
    let tagTop = boxTop - TAG_PX * mmPerPx;
    while (usedTags.some(([x, y]) => Math.abs(x - boxLeft) < (TAG_PX + 1) * mmPerPx && Math.abs(y - tagTop) < (TAG_PX + 1) * mmPerPx)) tagTop -= TAG_STEP_PX * mmPerPx;
    usedTags.push([boxLeft, tagTop]);
    const group = svgElement("g", { class: "bv-problem", opacity: this.chosen === null || isChosen ? 1 : .55 });
    if (!isTrack) group.append(this.boxShape([boxLeft, boxTop, boxLeft + widthMm, boxTop + heightMm], { rx: 3 * mmPerPx, fill: isChosen ? "transparent" : "#ff4d4d22", stroke: color, "stroke-width": (isChosen ? 3 : 2) * mmPerPx }));
    group.append(svgElement("line", { x1: boxLeft + mmPerPx, y1: tagTop, x2: boxLeft + mmPerPx, y2: boxTop, stroke: color, "stroke-width": 2 * mmPerPx }), svgElement("rect", { x: boxLeft, y: tagTop, width: TAG_PX * mmPerPx, height: TAG_PX * mmPerPx, fill: color }),
      svgElement("text", { x: boxLeft + TAG_PX / 2 * mmPerPx, y: tagTop + 14.5 * mmPerPx, "font-size": 13 * mmPerPx, "font-weight": 700, "text-anchor": "middle", fill: "#1a0000" }, String(index + 1)));
    if (isChosen && problem.label) group.append(this.problemLabel(problem.label, boxLeft, tagTop, mmPerPx));
    group.addEventListener("click", () => { if (!this.isDragging) this.choose(index); });
    return group;
  }
  /** The chosen problem's words beside its number, kept inside the picture. */
  problemLabel(text, tagLeft, tagTop, mmPerPx) {
    const besideTag = tagLeft + (TAG_PX + 7) * mmPerPx, lastStart = this.view[0] + this.view[2] - (text.length * LABEL_CHAR_PX + 6) * mmPerPx, isCrowded = besideTag > lastStart;
    return svgElement("text", { x: Math.max(this.view[0] + 4 * mmPerPx, Math.min(besideTag, lastStart)), y: tagTop + (isCrowded ? -7 : 14) * mmPerPx, "font-size": 13 * mmPerPx, "font-weight": 600, fill: "#fff", stroke: "#101418", "stroke-width": 4 * mmPerPx, "paint-order": "stroke" }, text);
  }

  // ---- choosing a problem ----------------------------------------------------------------------------------
  choose(index) {
    this.chosen = index; this.isWide = false;
    const problem = this.data.problems[index];
    this.drawList(); this.markChosen();
    const row = problem && this.layers.find(one => one.layer === problem.layer);
    if (row) row.root.scrollIntoView({ block: "nearest" });
    this.flyTo(this.homeView());
  }
  /** Bring every shown layer in line with the chosen problem. */
  markChosen() {
    const problem = this.data.problems[this.chosen];
    for (const row of this.layers) this.showInRow(row, problem && problem.layer === row.layer ? problem : null, problem);
    this.showWholeButtons(); this.drawNote();
  }
  showInRow(row, problem, chosenProblem) {
    const originalLayer = problem ? problem.original_layer : row.layer;
    if (row.original.layer !== originalLayer) this.drawCopper(row.original, originalLayer);
    row.root.classList.toggle("on", !!problem);
    row.caption.replaceChildren(problem && originalLayer !== row.layer ? element("b", {}, `Original on ${originalLayer} (it runs there)`) : "Original routing", problem && problem.kind !== "none" && !problem.is_original_near ? " (not near this spot)" : "");
    const isOn = net => chosenProblem.nets.includes(net);
    for (const panel of [row.submitted, row.original]) {
      panel.nets.classList.toggle("bv-dimmed", !!chosenProblem && chosenProblem.nets.length > 0);
      for (const shape of panel.nets.children) shape.classList.toggle("on", !!chosenProblem && isOn(shape.dataset.net));
    }
  }
  drawList() {
    this.list.replaceChildren(...this.data.problems.map((problem, i) => element("button", { type: "button", class: "bv-item", "aria-pressed": String(i === this.chosen), on: { click: () => this.choose(i === this.chosen ? null : i) } },
      element("span", { class: "bv-number " + problem.kind }, i + 1),
      element("span", {}, element("b", {}, problem.title), element("small", {}, problem.sub), i === this.chosen ? element("ul", {}, problem.checks.map(name => element("li", {}, name))) : null))));
  }
  drawNote() {
    const problem = this.data.problems[this.chosen], row = problem && this.layers.find(one => one.layer === problem.layer);
    for (const note of [...this.layers.map(one => one.note), this.looseNote]) { note.replaceChildren(); note.hidden = true; }
    if (!problem) return;
    const note = row ? row.note : this.looseNote;
    note.hidden = false;
    note.append(element("div", { class: "bv-facts" }, element("p", {}, problem.text), problem.side_view ? this.sideView(problem.side_view) : null), this.explanationPart(problem));
  }
  sideView(rows) {
    const drawing = svgElement("svg", { width: 270, height: rows.length * 26, viewBox: `0 0 270 ${rows.length * 26}`, role: "img", "aria-label": "Side view of the layers: " + rows.map(row => row.layer + " " + row.what).join(", ") });
    rows.forEach(({ layer, what, role }, i) => {
      const y = 6 + i * 26, isPlane = role === "plane" || role === "gap", color = { plane: PLANE_COLOR, gap: "none", net: COPPER_COLOR, other: OTHER_COLOR }[role];
      drawing.append(svgElement("rect", { x: isPlane ? 1 : 46, y, width: isPlane ? 118 : 26, height: 9, fill: color, ...(role === "gap" ? { stroke: PLANE_COLOR, "stroke-dasharray": "4 3" } : {}) }), svgElement("text", { x: 130, y: y + 9, "font-size": 12, fill: "currentColor" }, `${layer}  ${what}`));
    });
    return drawing;
  }
  toggleOriginal() {
    const isHidden = this.layerColumn.classList.toggle("bv-solo");
    this.originalButton.textContent = isHidden ? "Show original" : "Hide original";
    this.setView(this.view);
  }

  // ---- Explain failure -------------------------------------------------------------------------------------
  /** The Explain button of a problem, or what it led to: waiting, Claude's explanation, or an error with a retry. */
  explanationPart(problem) {
    const explanation = this.data.explanations[problem.id], error = this.explainErrors[problem.id];
    if (this.explaining.has(problem.id)) return element("div", { class: "bv-explain hint", role: "status" }, "Claude is looking at this failure. It usually takes under a minute…");
    if (explanation) return element("div", { class: "bv-explain bv-answer" }, explanation.reply.split(/\n+/).filter(line => line.trim()).map(line => this.explanationLine(line)),
      element("p", { class: "hint" }, "Written by Claude; check it before relying on it.", element("button", { type: "button", class: "owner-only", on: { click: () => this.openChat(problem, explanation) } }, "Ask a follow-up")));
    return element("div", { class: "bv-explain" }, error ? element("p", { class: "bv-error" }, "No explanation: " + error) : null,
      element("button", { type: "button", class: "owner-only", on: { click: () => this.explain(problem) } }, error ? "Try again" : "Explain failure"),
      element("span", { class: "hint guest-only" }, "No explanation written for this one yet."));
  }
  explanationLine(markedLine) {
    const line = markedLine.replaceAll("**", "");
    const label = EXPLANATION_LABEL.exec(line);
    return element("p", {}, label ? element("b", {}, label[1] + ". ") : null, label ? line.slice(label[0].length) : line);
  }
  async explain(problem) {
    this.explaining.add(problem.id); delete this.explainErrors[problem.id]; this.drawNote();
    try {
      this.data.explanations[problem.id] = await askClaude("/api/board/explain", { run: this.runId, problem: problem.id });
    } catch (error) { this.explainErrors[problem.id] = error.message; }
    this.explaining.delete(problem.id);
    this.drawNote();
  }

  /** Left and right step through the problems, Escape shows the whole board. Returns whether the key was used. */
  handleKey(key) {
    const count = this.data ? this.data.problems.length : 0;
    if (key === "Escape" && this.data) { if (!this.isWide) this.toggleWhole(); return true; }
    if (!count || !["ArrowRight", "ArrowLeft"].includes(key)) return false;
    const step = key === "ArrowRight" ? 1 : -1;
    this.choose(this.chosen === null ? (step === 1 ? 0 : count - 1) : (this.chosen + step + count) % count);
    return true;
  }
}
