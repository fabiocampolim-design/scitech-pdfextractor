// SPDX-License-Identifier: Apache-2.0
"use strict";

const $ = (id) => document.getElementById(id);
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
const paths = {
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  down: "m7 10 5 5 5-5",
  keyboard: "M2 6h20v12H2zM5 10h1m2 0h1m2 0h1m2 0h1m2 0h1M7 14h10",
  outline: "M3 5h18v14H3zM9 5v14m3-10h6m-6 4h5",
  close: "m6 6 12 12M18 6 6 18",
  page: "M5 3h9l5 5v13H5zM14 3v5h5M8 12h8m-8 4h6",
  region: "M3 8V3h5m8 0h5v5m0 8v5h-5m-8 0H3v-5M8 8h8v8H8z",
  external: "M13 4h7v7m0-7-10 10M9 6H4v14h14v-5",
  left: "m14 5-7 7 7 7",
  right: "m9 5 7 7-7 7",
  minus: "M5 12h14",
  plus: "M5 12h14m-7-7v14",
  reading: "M3 5q5-2 9 1 5-3 9-1v14q-5-2-9 1-4-3-9-1zM12 6v14",
  link: "M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7",
  compare: "M3 5h8v14H3zM14 8h7v13h-7z",
  edit: "m4 16 12-12q1-1 2 0l2 2q1 1 0 2L8 20l-5 1zM14 6l4 4",
  moveUp: "M12 20V4m-6 6 6-6 6 6",
  moveDown: "M12 4v16m-6-6 6 6 6-6",
  trash: "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  undo: "M4 11h10a6 6 0 0 1 0 12m-5-17-5 5 5 5",
  flag: "M5 21V4m0 1c5-4 9 4 15 0l-3 5 3 4c-6 4-10-4-15 0",
  more: "M5 12h.05m6.95 0h.05m6.95 0h.05",
  check: "m4 12 5 5L20 6",
};
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg"),
    path = document.createElementNS(ns, "path");
  svg.setAttribute("class", "icon");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", paths[name]);
  if (name === "more") path.setAttribute("stroke-width", "4");
  svg.append(path);
  return svg;
}
document.querySelectorAll("[data-icon]").forEach((node) => node.append(icon(node.dataset.icon)));

const mathOptions = { trust: false, throwOnError: true, maxExpand: 1000, maxSize: 25, strict: "ignore" };
const delimiters = [
  { left: "$$", right: "$$", display: true },
  { left: "\\[", right: "\\]", display: true },
  { left: "\\(", right: "\\)", display: false },
  { left: "$", right: "$", display: false },
];
const parser = window.markdownit?.({ html: true, linkify: false, typographer: false });
if (parser && window.texmath) {
  parser.use(texmath, { engine: window.katex || {}, delimiters: ["dollars", "brackets", "beg_end"] });
  for (const name of ["math_inline", "math_inline_double", "math_block", "math_block_eqno"]) {
    parser.renderer.rules[name] = (tokens, idx) => {
      const token = tokens[idx];
      const number = name === "math_block_eqno" ? " (" + parser.utils.escapeHtml(token.info) + ")" : "";
      return (
        '<span data-review-math="' +
        (name === "math_inline" ? "inline" : "display") +
        '">' +
        parser.utils.escapeHtml(token.content) +
        "</span>" +
        number
      );
    };
  }
}
const allowedTags = (
  "p br hr h1 h2 h3 h4 h5 h6 b strong em i s del sub sup ul ol li blockquote " +
  "pre code span div a img figure figcaption table caption colgroup col tbody thead tfoot tr th td dl dt dd"
).split(" ");
function renderMath(node, tex, display) {
  try {
    katex.render(tex, node, { ...mathOptions, displayMode: display });
  } catch {
    node.className = "math-error";
    node.textContent = tex;
    node.title = "Formula could not be typeset. Literal LaTeX is shown.";
  }
}
function markdown(value, kind) {
  const node = element("div", "markdown"),
    source = String(value ?? "");
  if (!source.trim()) {
    node.append(element("span", "empty-reading", "No extracted text."));
    return node;
  }
  if (!parser || !window.DOMPurify) {
    node.append(element("pre", "raw-text", source));
    return node;
  }
  if (["equation", "display", "formula"].includes(kind) && !/^(?:\s*(?:\$|\\\[|\\\(|```))/.test(source)) {
    renderMath(node, source, true);
    return node;
  }
  // The inert template prevents resource loading while untrusted Markdown/HTML is parsed.
  const template = document.createElement("template");
  template.innerHTML = parser.render(source);
  for (const img of template.content.querySelectorAll("img")) {
    const src = img.getAttribute("src") || "";
    const local = /^assets\/([a-f0-9]{64}\.(?:png|jpeg|jpg|webp|gif|bmp))$/.exec(src);
    if (local) {
      img.setAttribute("src", "/asset/" + local[1]);
    } else if (!/^\/asset\/[a-z0-9_-]+\.[a-z0-9]+$/i.test(src)) {
      img.replaceWith(element("span", "", img.alt ? "[Image: " + img.alt + "]" : "[Image unavailable]"));
    }
  }
  const safe = DOMPurify.sanitize(template.content, {
    RETURN_DOM_FRAGMENT: true,
    ALLOWED_TAGS: allowedTags,
    ALLOWED_ATTR: ["src", "alt", "title", "colspan", "rowspan", "scope", "start", "data-review-math"],
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
  });
  node.append(safe);
  for (const marker of node.querySelectorAll("[data-review-math]")) {
    renderMath(marker, marker.textContent, marker.dataset.reviewMath === "display");
  }
  for (const table of node.querySelectorAll("table")) {
    if (window.renderMathInElement && window.katex) {
      renderMathInElement(table, {
        ...mathOptions,
        delimiters,
        ignoredClasses: ["katex"],
        errorCallback: () => {},
      });
    }
    const wrapper = element("div", "table-scroll");
    table.replaceWith(wrapper);
    wrapper.append(table);
  }
  for (const img of node.querySelectorAll("img")) img.loading = "lazy";
  return node;
}

const statusLabels = { pending: "Awaiting review", approved: "Approved by reviewer", deferred: "Deferred" };
const kindLabels = {
  display: "Equation",
  equation: "Equation",
  formula: "Equation",
  para: "Paragraph",
  text: "Paragraph",
  image: "Figure",
  figure: "Figure",
  table: "Table",
  heading: "Heading",
  list: "List",
  extra: "Extra reading",
};
const prettyEngine = (key) =>
  ({ mineru: "MinerU", quick: "Quick", docling: "Docling", marker: "Marker", reviewer: "Reviewer" })[key] ||
  key ||
  "Unknown engine";
const selectedReadingKey = (item) =>
  item.reading_key && item.candidate_metadata?.[item.reading_key]?.engine === item.engine &&
  item.alternatives?.[item.reading_key] === item.text ? item.reading_key : item.engine;
const readingLabel = (item, key = selectedReadingKey(item)) =>
  item.candidate_metadata?.[key]?.label || prettyEngine(key);
const kindLabel = (item) => kindLabels[item.kind] || item.kind || "Reading";
const statusLabel = (section) => statusLabels[section.status] || section.status || "Awaiting review";
function dot(status) {
  return element("span", "state-dot " + (statusLabels[status] ? status : "pending"));
}
function pageLabel(items) {
  const pages = [...new Set(items.flatMap((item) => (item.locations || []).map((loc) => loc.page)))].sort(
    (a, b) => a - b,
  );
  if (!pages.length) return "";
  return (pages.length === 1 ? "p. " : "pp. ") + pages.join(", ");
}
let model,
  ordered = [],
  byId = new Map(),
  sections = new Map(),
  activeId = null,
  sectionId = null;
let raw = false,
  busy = false,
  pageNumber = 1,
  zoom = 1,
  drawing = null,
  drag = null,
  messageTimer;
let itemNodes = new Map(),
  boxes = new Map(),
  pageNodes = new Map(),
  outlineRows = new Map();
const active = () => byId.get(activeId);
const section = () => sections.get(sectionId);
const currentNode = () => itemNodes.get(activeId)?.node;
function announce(text, error = false) {
  clearTimeout(messageTimer);
  const node = $("message");
  node.textContent = text;
  node.classList.toggle("error", error);
  node.hidden = false;
  messageTimer = setTimeout(
    () => {
      node.hidden = true;
    },
    error ? 12000 : 4300,
  );
}
function button(label, fn, cls = "") {
  const node = element("button", cls, label);
  node.type = "button";
  node.onclick = fn;
  return node;
}
function link(label, url, download = true) {
  const node = element("a", "download", label);
  node.href = url;
  if (download) node.download = "";
  else {
    node.target = "_blank";
    node.rel = "noopener";
  }
  return node;
}
const dockTitles = [
  "Compare readings",
  "Edit reading",
  "Describe figure",
  "Resolve figure",
  "Flag a problem",
  "Flag section",
  "Item history",
];
function layoutDock() {
  if (!$("dialog").open || !$("dialog").classList.contains("docked")) return;
  const rect = document.querySelector(".reading").getBoundingClientRect();
  for (const [name, value] of Object.entries({
    left: rect.left,
    top: rect.top,
    width: rect.width,
    height: rect.height,
  })) {
    $("dialog").style.setProperty("--dock-" + name, value + "px");
  }
}
new ResizeObserver(layoutDock).observe(document.querySelector(".reading"));
function showDialog(title, ...content) {
  $("dialog-title").textContent = title;
  $("dialog-body").replaceChildren(...content);
  const dock = dockTitles.includes(title) && innerWidth > 700;
  if ($("dialog").open && dock !== $("dialog").classList.contains("docked")) $("dialog").close();
  $("dialog").classList.toggle("docked", dock);
  if (!$("dialog").open) {
    if (dock) $("dialog").show();
    else $("dialog").showModal();
  }
  layoutDock();
  $("dialog-body").scrollTop = 0;
}
function closeDialog() {
  if ($("dialog").open) $("dialog").close();
}
$("close-dialog").onclick = closeDialog;
$("dialog").addEventListener("click", (event) => {
  if (event.target === $("dialog")) {
    const box = $("dialog").getBoundingClientRect();
    if (
      event.clientX < box.left ||
      event.clientX > box.right ||
      event.clientY < box.top ||
      event.clientY > box.bottom
    )
      closeDialog();
  }
});
function options(title, choices) {
  const list = element("div", "option-list");
  list.append(...choices);
  showDialog(title, list);
}
function field(label, input) {
  const wrap = element("label", "field");
  wrap.append(element("span", "", label), input);
  return wrap;
}
function selectOptions(entries) {
  const select = element("select");
  for (const [value, label] of entries) {
    const opt = element("option", "", label);
    opt.value = value;
    select.append(opt);
  }
  return select;
}
function validationText(check) {
  if (!check || !check.status) return "";
  return (
    {
      unavailable: "Automated check unavailable",
      stale: "Automated check out of date",
      failed: "Automated check failed",
      completed: check.flag === true ? "Automated check flagged" : "Automated check completed",
    }[check.status] || check.status
  );
}

function validationDetail(check) {
  const details = [];
  if (check.status !== "stale" && Number.isFinite(check.similarity)) {
    details.push("Source-image similarity " + Number(check.similarity.toPrecision(5)) + " (0–1).");
  }
  if (check.error || check.reason) details.push(check.error || check.reason);
  if (check.status === "completed" && check.flag === true) {
    details.push("Compare the rendered equation with the highlighted source region before approving.");
  }
  return details.join(" ");
}

function makeItem(item) {
  const node = element("article", "read-item");
  node.dataset.itemId = item.id;
  node.tabIndex = -1;
  node.setAttribute("aria-label", kindLabel(item));
  node.onclick = () => {
    if (!drawing) activate(item.id, { source: true });
  };
  return node;
}
function excerptControls(id) {
  const controls = element("fieldset", "excerpt-tools");
  controls.setAttribute("aria-label", "Excerpt actions");
  for (const [label, glyph, direction] of [
    ["Move excerpt up", "moveUp", "up"],
    ["Move excerpt down", "moveDown", "down"],
    ["Delete excerpt", "trash"],
  ]) {
    const control = button("", (event) => {
      event.stopPropagation();
      if (busy || drawing) return;
      activate(id, { source: true, focus: true });
      if (direction) act("move_item", { direction });
      else act("delete_item");
    }, "quiet");
    control.title = direction ? label : "Delete excerpt (Delete when selected)";
    control.setAttribute("aria-label", label);
    control.append(icon(glyph));
    controls.append(control);
  }
  return controls;
}
function needsReview(item) {
  return item.needs_decision || (item.optional && !item.resolved);
}
function issueLabels(item) {
  const labels = item.figure_issues?.length ? ["Figure needs a local image or description"] : [];
  if (!needsReview(item)) return labels;
  if (item.source_gap) labels.push("Unmatched source region");
  else if (item.optional && !item.resolved) labels.push("Alternative-only reading");
  if (item.number_choice_required) labels.push("Check disputed number");
  else if (item.needs_decision && (!item.source_gap || item.retry_batch)) labels.push("Flagged");
  return labels;
}
function updateItem(item, owner, { node, controls }) {
  const selected = item.id === activeId;
  node.classList.toggle("selected", selected);
  node.setAttribute("aria-current", String(selected));
  node.tabIndex = selected ? 0 : -1;
  for (const control of controls.children) control.tabIndex = node.tabIndex;
  const labels = issueLabels(item);
  const issueKey = labels.join(" · ");
  if (issueKey !== (node.dataset.issue || "") || (issueKey && !node.querySelector(".issue-label"))) {
    node.dataset.issue = issueKey;
    node.querySelector(":scope > .issue-label")?.remove();
    if (issueKey) {
      const label = element("div", "issue-label", issueKey);
      label.prepend(icon(item.source_gap ? "region" : labels.includes("Flagged") ? "flag" : "compare"));
      controls.after(label);
    }
  }
  const parts = [];
  if (selected) parts.push(kindLabel(item), readingLabel(item));
  else if (item.engine && (item.engine !== model.engine || item.reading_key)) parts.push(readingLabel(item));
  if (item.position_uncertain || !item.locations?.length) parts.push("Position uncertain");
  if (!labels.length && item.included === false) parts.push("Omitted");
  if (item.numbers_differ?.length) parts.push("Numbers differ");
  if (item.cleanup?.some((proposal) => proposal.original && item.text.includes(proposal.original)))
    parts.push("Cleanup proposal");
  if (item.retry_status) parts.push(String(item.retry_status));
  const validation = ["display", "equation", "formula"].includes(item.kind)
    ? validationText(item.validation)
    : "";
  if (validation) parts.push(validation);
  if (owner.status === "approved" && validation) parts.push("Approved by reviewer");
  let info = node.querySelector(":scope > .item-info");
  if (!parts.length) {
    info?.remove();
    return;
  }
  if (!info) {
    info = element("div", "item-info");
    node.append(info);
  }
  info.replaceChildren(
    ...parts.map((part) =>
      element("span", /uncertain|unavailable|failed|flagged|out of date|proposal/.test(part) ? "warn" : "", part),
    ),
  );
  info.title = validation ? validationDetail(item.validation) : "";
}
function isCaption(item) {
  return /^\s*(?:\**Fig(?:ure)?\.?\s*[\dA-Z]|<figcaption\b)/i.test(item.text);
}
function descriptionNote(text) {
  const note = element("div", "description");
  note.append(element("strong", "", "Reviewer description"), document.createTextNode(text));
  return note;
}
function renderPaper() {
  const old = itemNodes;
  itemNodes = new Map();
  const sheet = document.createDocumentFragment();
  for (const [index, owner] of model.sections.entries()) {
    const segment = element("section", "paper-section");
    const label = element("div", "section-kicker");
    label.append(
      dot(owner.status),
      element("span", "", "Section " + (index + 1)),
      element("span", "", "·"),
      element("span", "", statusLabel(owner)),
    );
    const ref = pageLabel(owner.items);
    if (ref) label.append(element("span", "section-name", ref));
    if (owner.retry_status) label.title = owner.retry_status;
    segment.append(label);
    let pendingDescription = "";
    for (const item of owner.items) {
      if (pendingDescription && item.included !== false && !isCaption(item)) {
        segment.append(descriptionNote(pendingDescription));
        pendingDescription = "";
      }
      const key = JSON.stringify([raw, item.kind, item.text, item.preview]);
      const cached = old.get(item.id),
        node = cached?.node || makeItem(item),
        controls = cached?.controls || excerptControls(item.id);
      if (!cached || key !== cached.key) {
        node.replaceChildren(
          controls,
          raw ? element("pre", "raw-text", item.text) : markdown(item.preview ?? item.text, item.kind),
        );
      }
      controls.children[0].disabled = item.id === ordered[0].item.id;
      controls.children[1].disabled = item.id === ordered.at(-1).item.id;
      controls.disabled = busy;
      const row = { key, node, controls };
      itemNodes.set(item.id, row);
      updateItem(item, owner, row);
      segment.append(node);
      if (item.description && item.included !== false) pendingDescription = item.description;
    }
    if (pendingDescription) segment.append(descriptionNote(pendingDescription));
    if (!owner.items.length)
      segment.append(element("p", "shell-note", "This section has no candidate text."));
    sheet.append(segment);
  }
  if (model.reference_candidates) {
    const box = element("section", "reference-choice");
    box.append(
      element("h2", "", "Choose a reference reading"),
      element("p", "", prettyEngine(model.engine) + " supplied no content to compare."),
    );
    if (model.reference_candidates.length) {
      for (const engine of model.reference_candidates)
        box.append(button("Use " + prettyEngine(engine) + " as reference", () => act("choose_reference", { engine })));
    } else {
      box.append(element("p", "", "Open this run with --alternative-run and a completed reading of the same PDF."));
    }
    sheet.append(box);
  } else if (!model.sections.length) {
    const empty = element("div", "shell-note");
    empty.append(element("p", "", "No engine produced a reading for this run."));
    for (const attempt of model.attempts || [])
      empty.append(
        element(
          "p",
          "",
          [
            attempt.engine,
            attempt.status || (attempt.ok === false ? "Failed" : ""),
            attempt.note || attempt.error || attempt.reason,
          ]
            .filter(Boolean)
            .join(" · "),
        ),
      );
    sheet.append(empty);
  }
  $("paper").replaceChildren(sheet);
}
function renderOutline() {
  outlineRows = new Map();
  const list = document.createDocumentFragment();
  for (const [index, owner] of model.sections.entries()) {
    const row = button(
      "",
      () => {
        setDrawer(false);
        activateSection(owner.id);
      },
      "outline-row",
    );
    row.dataset.sectionId = owner.id;
    row.append(
      element("span", "outline-index", String(index + 1).padStart(2, "0")),
      element("span", "outline-label", owner.title || "Untitled section"),
      dot(owner.status),
    );
    row.title = statusLabel(owner) + (pageLabel(owner.items) ? " · " + pageLabel(owner.items) : "");
    outlineRows.set(owner.id, row);
    const group = element("div", "outline-entry");
    group.append(row);
    const total = owner.items.filter(needsReview).length;
    if (total) {
      const issues = button(total + " to review", () => {
        setDrawer(false);
        showIssues(owner);
      }, "outline-issues");
      issues.setAttribute("aria-label", total + (total === 1 ? " item" : " items") + " to review in " + owner.title);
      group.append(issues);
    }
    list.append(group);
  }
  $("section-list").replaceChildren(list);
}
function issueExcerpt(item) {
  const node = itemNodes.get(item.id)?.node;
  if (item.kind === "table") {
    const cells = node?.querySelector("tr")?.cells;
    if (cells?.length) return Array.from(cells, (cell) => cell.textContent.trim()).join(" · ");
  }
  if (item.kind === "figure" || item.kind === "image") {
    return node?.querySelector("img")?.alt || item.description || "Figure";
  }
  const excerpt = item.text || item.reason || kindLabel(item);
  return excerpt.replace(/<!--[\s\S]*?-->/g, "").replace(/<br\s*\/?>/gi, " ")
    .replace(/\s+/g, " ").trim().slice(0, 140);
}
function showIssues(owner) {
  const list = element("div", "issue-list");
  for (const [i, item] of owner.items.entries()) {
    if (!needsReview(item)) continue;
    const row = button("", () => {
      closeDialog();
      activate(item.id, { source: true, reading: true, focus: true });
    }, "issue-row");
    const meta = element("span", "issue-meta");
    meta.append(element("span", "", "Item " + (i + 1)), element("strong", "", issueLabels(item).join(" · ")));
    if (!item.source_gap && item.engine) meta.append(element("span", "", readingLabel(item)));
    const ref = pageLabel([item]) || (item.anchor_page ? "near p. " + item.anchor_page : "");
    if (ref) meta.append(element("span", "issue-page", ref));
    row.append(meta, element("span", "issue-excerpt", issueExcerpt(item)));
    list.append(row);
  }
  showDialog("Items to review", element("h3", "issue-section", owner.title), list);
}
function validBox(bbox) {
  return (
    Array.isArray(bbox) &&
    bbox.length === 4 &&
    bbox.every((n) => Number.isFinite(n) && n >= 0 && n <= 1000) &&
    bbox[2] > bbox[0] &&
    bbox[3] > bbox[1]
  );
}
function position(node, bbox) {
  const [x0, y0, x1, y1] = bbox;
  const highlight = node.classList.contains("page-box");
  function inset(start, end) {
    const edge = start / 10 + "%";
    if (!highlight) return edge;
    // Leave room for the stroke outside the ink and at least 16 screen pixels for a tiny glyph.
    const middle = (start + end) / 20 + "%";
    return `clamp(0px, min(calc(${edge} - 3px), calc(${middle} - 8px)), calc(100% - 16px))`;
  }
  Object.assign(node.style, {
    left: inset(x0, x1),
    right: inset(1000 - x1, 1000 - x0),
    top: inset(y0, y1),
    bottom: inset(1000 - y1, 1000 - y0),
  });
}
function renderPages() {
  // Keep page images and their scroll positions across saves.
  if (!pageNodes.size) {
    for (const p of model.pages) {
      const node = element("div", "source-page");
      node.dataset.page = p.number;
      node.style.aspectRatio = p.width + " / " + p.height;
      const img = element("img", "page-image");
      img.alt = "Original PDF page " + p.number;
      img.loading = p.number === 1 ? "eager" : "lazy";
      img.onerror = () => {
        const error = element("div", "page-error");
        error.append(
          element("span", "", "Page preview unavailable."),
          link("Open original PDF", "/source.pdf#page=" + p.number, false),
        );
        node.prepend(error);
      };
      img.src = "/page/" + p.number + ".png";
      node.append(img);
      $("pages").append(node);
      pageNodes.set(p.number, node);
    }
  }
  for (const refs of boxes.values()) for (const ref of refs) ref.remove();
  boxes = new Map();
  const overlays = [];
  for (const { item } of ordered) {
    const refs = [];
    for (const loc of item.locations || []) {
      const page = pageNodes.get(loc.page);
      if (!page || !validBox(loc.bbox)) continue;
      const box = button(
        "",
        () => {
          if (!drawing) activate(item.id, { source: true, sourceBox: box, reading: true });
        },
        "page-box",
      );
      box.tabIndex = -1;
      box.setAttribute("aria-label", kindLabel(item) + " on page " + loc.page);
      if (loc.method === "pdf_text_context") box.title = "Matched in PDF text layer";
      position(box, loc.bbox);
      const [left, top, right, bottom] = loc.bbox;
      overlays.push({ box, page, area: (right - left) * (bottom - top) });
      refs.push(box);
    }
    boxes.set(item.id, refs);
  }
  // A glyph inside an equation or paragraph must receive clicks ahead of its enclosing region.
  overlays.sort((a, b) => b.area - a.area);
  for (const { page, box } of overlays) page.append(box);
  $("page-number").max = model.pages.length;
  $("page-total").textContent = "/ " + model.pages.length;
}
function precedingSource(item) {
  const index = ordered.indexOf(byId.get(item.id));
  for (let i = index - 1; i >= 0; i--) {
    const id = ordered[i].item.id;
    const box = boxes.get(id)?.findLast((node) =>
      !item.anchor_page || Number(node.parentElement.dataset.page) === item.anchor_page,
    );
    if (box) return { id, box };
  }
  return null;
}
function showSourceContext(item) {
  const previous = precedingSource(item);
  if (previous) showSourceBox(previous.box);
  else if (item.anchor_page && item.anchor_page !== pageNumber) gotoPage(item.anchor_page);
}
function updateSourceNotice(item) {
  const unlocated = item && !boxes.get(item.id)?.length;
  const textLayer = item?.locations?.some((loc) => loc.method === "pdf_text_context");
  $("source-location").hidden = !unlocated && !textLayer;
  $("source-location").classList.toggle("uncertain", !!unlocated);
  const previous = unlocated && precedingSource(item);
  const jump = $("preceding-reading");
  jump.hidden = !previous;
  if (previous) {
    jump.textContent = "Go to preceding reading · p. " + previous.box.parentElement.dataset.page;
    jump.onclick = () =>
      activate(previous.id, { source: true, sourceBox: previous.box, reading: true, focus: true });
  }
  $("place-item").hidden = !unlocated || !model.pages.length;
  $("place-item").disabled = busy;
  let message = textLayer ? "Matched in PDF text layer." : "";
  if (unlocated) {
    message = "Exact source location unknown.";
    if (item.anchor_page) message += " Estimated page " + item.anchor_page + ".";
  }
  $("location-status").textContent = message;
}
$("place-item").onclick = () => beginDraw("locate");
function updateSelection(oldId) {
  for (const id of new Set([oldId, activeId])) {
    const entry = byId.get(id),
      row = itemNodes.get(id);
    if (!entry || !row) continue;
    updateItem(entry.item, entry.owner, row);
    for (const box of boxes.get(id) || []) box.classList.toggle("selected", id === activeId);
  }
  for (const [key, row] of outlineRows) {
    row.classList.toggle("active", key === sectionId);
    row.setAttribute("aria-current", key === sectionId ? "true" : "false");
  }
  const owner = section(),
    item = active()?.item,
    done = owner?.status === "approved";
  updateSourceNotice(item);
  $("active-section").textContent = owner ? owner.title || "Untitled section" : "No sections";
  $("active-status").textContent = owner ? statusLabel(owner) : "";
  const total = owner?.items.filter(needsReview).length || 0;
  const issues = $("section-issues");
  issues.hidden = !total;
  if (total) {
    issues.textContent = total + " to review";
    issues.title = "Show items to review in " + owner.title;
  }
  $("status-dot").className = "state-dot " + (owner?.status || "");
  $("approve").lastElementChild.textContent = done ? "Reopen section" : "Approve section";
  $("defer").disabled = !owner || busy || owner.status === "deferred";
  for (const key of ["approve", "section-actions"]) $(key).disabled = busy || !owner;
  for (const key of ["retry", "edit", "compare", "item-actions"]) $(key).disabled = busy || !item;
  $("mark").disabled = busy || !model.pages.length || !!model.reference_candidates;
  $("export").disabled = !!model.reference_candidates;
  $("undo-delete").hidden = !model.last_deleted;
  $("undo-delete").disabled = busy;
  const index = ordered.indexOf(active());
  $("prev-item").disabled = index <= 0;
  $("next-item").disabled = index < 0 || index + 1 >= ordered.length;
  const count = 1 + Object.keys(item?.alternatives || {}).filter((engine) => engine !== item.engine).length;
  $("candidate-count").textContent = count;
}
let readingScrollTop = 0;
let sourceScrollTop = 0;
let sourceScrollLeft = 0;
let linkedScroll = true;
let centeredBox = null;
function sourceAligned() {
  const pages = $("pages");
  const atAnchorPage = !boxes.get(activeId)?.length && active()?.item.anchor_page === pageNumber;
  return (centeredBox !== null || atAnchorPage) &&
    sourceScrollTop === pages.scrollTop && sourceScrollLeft === pages.scrollLeft;
}
function showSourceBox(box) {
  const pages = $("pages"),
    pane = pages.getBoundingClientRect(),
    bounds = box.getBoundingClientRect();
  pages.scrollBy({
    top: (bounds.top + bounds.bottom) / 2 - pane.top - pages.clientHeight / 2,
    left: (bounds.left + bounds.right) / 2 - pane.left - pages.clientWidth / 2,
    behavior: "instant",
  });
  setSourcePage(Number(box.closest(".source-page").dataset.page));
  centeredBox = box;
}
// The reading line stays near the top of a long paper. At either end it
// travels to the viewport edge so even a short first or last item is reachable.
// Wheel tracking and item navigation use opposite directions of the same map.
function readingPosition(paper, value, fromScroll) {
  const height = paper.clientHeight, range = paper.scrollHeight - height;
  if (range <= 0) return 0;
  const inset = Math.min(85, height / 4);
  const start = Math.min(range / 2, inset), end = Math.max(start, range - height + inset);
  const scroll = [0, start, end, range];
  const content = [0, start + inset, end + inset, paper.scrollHeight];
  const [from, to] = fromScroll ? [scroll, content] : [content, scroll];
  for (let i = 1; i < from.length; i++) {
    if (value <= from[i] && from[i] > from[i - 1]) {
      const fraction = (value - from[i - 1]) / (from[i] - from[i - 1]);
      return to[i - 1] + fraction * (to[i] - to[i - 1]);
    }
  }
  return to.at(-1);
}
function scrollToActiveReading() {
  const paper = $("paper"), bounds = currentNode()?.getBoundingClientRect();
  if (!bounds) return;
  const itemTop = bounds.top - paper.getBoundingClientRect().top + paper.scrollTop;
  paper.scrollTop = readingPosition(paper, itemTop + Math.min(12, bounds.height / 2), false);
  readingScrollTop = paper.scrollTop;
}
function activate(id, { source = false, reading = false, focus = false, sourceBox = null } = {}) {
  if (drawing) cancelDraw();
  const previous = activeId,
    entry = byId.get(id);
  if (!entry) return;
  if (id !== previous && $("dialog").classList.contains("docked")) closeDialog();
  activeId = id;
  sectionId = entry.owner.id;
  updateSelection(previous);
  if (source) {
    const box = sourceBox || boxes.get(id)?.[0];
    if (box) showSourceBox(box);
    else showSourceContext(entry.item);
  }
  if (reading) scrollToActiveReading();
  if (focus) currentNode()?.focus({ preventScroll: true });
  readingScrollTop = $("paper").scrollTop;
}
function activateSection(id) {
  const owner = sections.get(id);
  if (!owner) return;
  if (owner.items.length) activate(owner.items[0].id, { source: true, reading: true, focus: true });
  else {
    const old = activeId;
    activeId = null;
    sectionId = id;
    updateSelection(old);
  }
}
function refresh(data, { keepReadingPosition = false, revealId = null } = {}) {
  const firstLoad = !model, alignSource = firstLoad || sourceAligned();
  const oldId = activeId, preferredId = revealId || oldId;
  const oldIndex = ordered.indexOf(byId.get(preferredId) || active());
  const sourceBoxIndex = boxes.get(activeId)?.indexOf(centeredBox);
  const paper = $("paper"), focusedReading = paper.contains(document.activeElement);
  const bounds = currentNode()?.getBoundingClientRect(), pane = paper.getBoundingClientRect();
  const top = paper.scrollTop;
  const alignReading = bounds && bounds.bottom > pane.top && bounds.top < pane.bottom;
  model = data;
  sections = new Map(model.sections.map((s) => [s.id, s]));
  ordered = model.sections.flatMap((owner) => owner.items.map((item) => ({ owner, item })));
  byId = new Map(ordered.map((entry) => [entry.item.id, entry]));
  const nearest = ordered[Math.min(oldIndex, ordered.length - 1)]?.item;
  const owner = sections.get(sectionId), first = owner ? owner.items[0] : ordered[0]?.item;
  activeId = [preferredId, nearest?.id, first?.id].find((id) => byId.has(id)) ?? null;
  sectionId = active()?.owner.id || (sections.has(sectionId) && sectionId) || model.sections[0]?.id;
  $("title").textContent = model.title;
  $("title").title = model.title;
  document.title = model.title + " · SciTech PDF Extractor";
  $("metadata").replaceChildren(
    element("span", "", prettyEngine(model.engine)),
    element("span", "", model.pages.length + (model.pages.length === 1 ? " page" : " pages")),
  );
  $("metadata").title = "Run " + model.run_id + " · SHA-256 " + model.sha256;
  const approved = model.sections.filter((s) => s.status === "approved").length;
  $("progress").max = Math.max(1, model.sections.length);
  $("progress").value = approved;
  $("progress-text").textContent = approved + " / " + model.sections.length;
  $("section-count").textContent = model.sections.length;
  renderOutline();
  renderPaper();
  renderPages();
  updateSelection(null);
  const followSource = alignSource || activeId !== oldId || !!revealId;
  if (activeId && (followSource || alignReading || focusedReading)) {
    activate(activeId, {
      source: followSource,
      sourceBox: oldId === activeId ? boxes.get(activeId)?.[sourceBoxIndex] : null,
      reading: !keepReadingPosition && alignReading,
      focus: focusedReading || !!revealId,
    });
  }
  if (keepReadingPosition) {
    paper.scrollTop = top;
    if (revealId) {
      const rect = currentNode()?.getBoundingClientRect();
      if (rect && (rect.top >= pane.bottom || rect.bottom <= pane.top))
        currentNode().scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }
  readingScrollTop = $("paper").scrollTop;
}
async function loadReview() {
  const response = await fetch("/api/review", { cache: "no-store" });
  if (!response.ok) throw Error("Could not open review (" + response.status + ").");
  return response.json();
}
async function act(action, extra = {}, { advance = false, after = null, file = null } = {}) {
  if (busy || !model) return;
  const oldSection = sectionId,
    oldId = activeId;
  const payload = { revision: model.revision, action, section: sectionId, item: activeId, ...extra };
  setBusy(true);
  const dialogOpen = $("dialog").open;
  if (dialogOpen) $("dialog-body").inert = true;
  let pending;
  if (action === "retry") {
    pending = element("p", "pending-retry", "Requesting the next engine’s reading…");
    pending.setAttribute("role", "status");
    if (dialogOpen) $("dialog-body").prepend(pending);
    else announce(pending.textContent);
    $("active-status").textContent = "Retry in progress…";
  }
  try {
    const res = await fetch(file ? "/api/figure?" + new URLSearchParams(payload) : "/api/action", {
      method: "POST",
      headers: { "Content-Type": file ? "application/octet-stream" : "application/json" },
      body: file || JSON.stringify(payload),
    });
    const next = await res.json();
    if (!res.ok || next.error) {
      if (res.status === 409) {
        refresh(await loadReview());
        throw Error(next.error || "Another reviewer changed this run. Check the updated reading.");
      }
      throw Error(next.error || "The change could not be saved.");
    }
    const stillAtAction = oldId === activeId && oldSection === sectionId;
    if (stillAtAction) {
      closeDialog();
      cancelDraw();
    }
    const excerptChange = ["move_item", "delete_item", "restore_item", "undo"].includes(action);
    refresh(next, {
      keepReadingPosition: excerptChange,
      revealId: stillAtAction && ["move_item", "restore_item", "undo"].includes(action) ? payload.item : null,
    });
    if (stillAtAction && action === "region" && !extra.append) {
      const owner = sections.get(oldSection) || section();
      const added = owner?.items.findLast((item) =>
        item.locations?.some(
          (loc) => loc.page === extra.page && JSON.stringify(loc.bbox) === JSON.stringify(extra.bbox),
        ),
      );
      if (added) activate(added.id, { source: true, reading: true });
    }
    if (advance && stillAtAction) {
      const index = model.sections.findIndex((s) => s.id === oldSection);
      const later = [...model.sections.slice(index + 1), ...model.sections.slice(0, index)];
      const target =
        later.find((s) => s.status === "pending") || later.find((s) => s.status !== "approved");
      if (target) activateSection(target.id);
    }
    if (action === "retry") announce(active()?.item.retry_status || "Retry recorded.");
    else
      announce(
        {
          approve: "Section approved.",
          reopen: "Section reopened.",
          defer: "Section deferred.",
          region: "Source region saved.",
          locate: "Item position saved.",
          move_item: "Excerpt moved.",
          delete_item: "Excerpt deleted.",
          restore_item: "Excerpt restored.",
          undo: "Change undone.",
        }[action] || "Changes saved.",
      );
    if (after && stillAtAction) queueMicrotask(after);
  } catch (err) {
    if ($("dialog").open) {
      const alert = element("p", "form-error", err.message);
      alert.setAttribute("role", "alert");
      $("dialog-body").querySelector(".form-error")?.remove();
      $("dialog-body").append(alert);
    } else announce(err.message, true);
  } finally {
    pending?.remove();
    $("dialog-body").inert = false;
    setBusy(false);
  }
}
function setBusy(value) {
  busy = value;
  for (const { controls } of itemNodes.values()) controls.disabled = value;
  updateSelection(null);
}
$("undo-delete").onclick = () => {
  if (model.last_deleted) act("restore_item", { item: model.last_deleted.id });
};

function rawPreviewDetails(text) {
  const details = element("details");
  details.append(element("summary", "", "Literal Markdown"), element("pre", "raw-text", text));
  return details;
}
function surrounding(item, direction) {
  const at = ordered.findIndex((entry) => entry.item.id === item.id);
  const neighbor = ordered[at + direction]?.item;
  if (!neighbor) return null;
  const wrap = element("div", "context-reading");
  wrap.append(
    element("div", "sample-label", direction < 0 ? "Preceding item" : "Following item"),
    markdown(neighbor.preview ?? neighbor.text, neighbor.kind),
  );
  return wrap;
}
function historyPanel(item) {
  const details = element("details");
  details.append(element("summary", "", "Decision history"));
  for (const event of [...(item.history || [])].reverse()) {
    const block = element("div", "proposal");
    block.append(element("h3", "", event.action + (event.at ? " · " + event.at : "")));
    const extraction = event.extraction;
    const engine = event.engine || extraction?.engine;
    if (engine) {
      block.append(
        element("p", "", [prettyEngine(engine), extraction?.package_version].filter(Boolean).join(" ")),
      );
    }
    if (extraction?.force_ocr) {
      block.append(element("p", "", ["Forced OCR", extraction.dpi ? extraction.dpi + " dpi" : "",
        extraction.color_mode?.toUpperCase()].filter(Boolean).join(" · ")));
    }
    if (event.run_id) block.append(element("p", "", "Extraction run · " + event.run_id));
    if (event.recorded_run_id)
      block.append(element("p", "", "Originally recorded as " + event.recorded_run_id + "."));
    for (const loc of extraction?.locations || []) {
      if (!Number.isInteger(loc.page) || !validBox(loc.bbox)) continue;
      block.append(
        link(
          "Page " + loc.page + " · Source box (0–1000) [" + loc.bbox.join(", ") + "]",
          "/source.pdf#page=" + loc.page,
          false,
        ),
      );
    }
    for (const key of ["reason", "note", "text", "original", "candidate"]) {
      if (typeof event[key] === "string" && event[key])
        block.append(element("p", key === "text" ? "literal" : "", event[key]));
    }
    details.append(block);
  }
  return details;
}
function sourceCrop(loc) {
  const page = model.pages.find((p) => p.number === loc.page);
  if (!page || !validBox(loc.bbox)) return null;
  const [x0, y0, x1, y1] = loc.bbox;
  const box = element("div", "source-crop");
  box.style.aspectRatio = (x1 - x0) * page.width + " / " + (y1 - y0) * page.height;
  const image = element("img");
  image.src = "/page/" + loc.page + ".png";
  image.alt = "Selected source region on page " + loc.page;
  Object.assign(image.style, {
    width: 100000 / (x1 - x0) + "%",
    height: 100000 / (y1 - y0) + "%",
    left: (-100 * x0) / (x1 - x0) + "%",
    top: (-100 * y0) / (y1 - y0) + "%",
  });
  box.append(image);
  return box;
}
function sourceReference(item, show = false) {
  const details = element("details", "source-reference");
  details.open = show;
  details.append(element("summary", "", "Source region" + ((item.locations || []).length > 1 ? "s" : "")));
  for (const loc of item.locations || []) {
    const crop = sourceCrop(loc);
    if (crop) details.append(crop);
  }
  const page = item.locations?.[0]?.page || item.anchor_page || pageNumber;
  details.append(link("Open original PDF · page " + page, "/source.pdf#page=" + page, false));
  return details;
}
function compareReadings() {
  const item = active()?.item;
  if (!item) return;
  const contents = [sourceReference(item)];
  if (item.reason) contents.push(element("p", "", "Flag reason · " + item.reason));
  if (item.retry_status) contents.push(element("p", "", item.retry_status));
  if (item.numbers_differ?.length) {
    contents.push(element("p", "number-warning", "Differing values · " + item.numbers_differ.join(", ")));
  }
  if (item.verdict) contents.push(element("p", "", "Engine comparison · " + item.verdict));
  if (item.validation && ["display", "equation", "formula"].includes(item.kind)) {
    contents.push(
      element(
        "p",
        item.validation.flag === true || ["unavailable", "stale"].includes(item.validation.status) ? "number-warning" : "",
        [validationText(item.validation), validationDetail(item.validation)].filter(Boolean).join(" · "),
      ),
    );
  }
  const context = element("details");
  context.append(element("summary", "", "Surrounding text"));
  const before = surrounding(item, -1),
    after = surrounding(item, 1);
  if (before) context.append(before);
  if (after) context.append(after);
  if (before || after) contents.push(context);
  const currentKey = selectedReadingKey(item);
  const readings = new Map([[currentKey, item.text], ...Object.entries(item.alternatives || {})]);
  // A manual edit can use the same engine label as an earlier candidate.
  const currentText = item.text;
  const candidates = [{ engine: currentKey, text: currentText, current: true, preview: item.preview }];
  for (const [engine, text] of readings) {
    if (engine !== currentKey || text !== currentText)
      candidates.push({ engine, text, preview: item.alternative_previews?.[engine] });
  }
  for (const choice of candidates) {
    const card = element("div", "candidate" + (choice.current ? " current" : ""));
    card.append(
      element("h3", "", readingLabel(item, choice.engine) + (choice.current ? " · Current reading" : "")),
      markdown(choice.preview ?? choice.text, item.kind),
      rawPreviewDetails(choice.text),
    );
    const canChooseCurrent = (item.needs_decision || item.optional) && !item.resolved;
    if (choice.text && (!choice.current || canChooseCurrent || item.needs_decision)) {
      const use = button(
        choice.current ? "Keep this reading" : "Use this reading",
        () => act("select", { engine: choice.engine }),
        "accent",
      );
      use.setAttribute("aria-label", (choice.current ? "Keep " : "Use ") +
        (item.candidate_metadata?.[choice.engine]?.label || choice.engine) + " reading");
      // A current manual correction can be retained even if its engine no longer has an original candidate.
      if (choice.current && item.alternatives?.[choice.engine] !== currentText)
        use.onclick = () => act("edit", { text: currentText });
      card.append(use);
    }
    contents.push(card);
  }
  for (const [engine, text] of Object.entries(item.context_candidates || {})) {
    const card = element("div", "candidate");
    card.append(
      element("h3", "", readingLabel(item, engine) + " · Partial or overlapping reading"),
      markdown(item.context_previews?.[engine] ?? text),
      rawPreviewDetails(text),
      button("Edit selected passage", () => editReading(false, text)),
    );
    contents.push(card);
  }
  for (const [index, proposal] of (item.cleanup || []).entries()) {
    const card = element("div", "proposal");
    card.append(
      element("h3", "", "Proposed cleanup" + (proposal.line ? " · raw line " + proposal.line : "")),
      element("p", "", proposal.reason),
      element("div", "sample-label", "Original"),
      element("pre", "literal", proposal.original),
      element("div", "sample-label", "Proposed"),
      element("pre", "literal", proposal.proposed || "(remove text)"),
    );
    const present = proposal.original && item.text.includes(proposal.original);
    if (present) card.append(button("Accept cleanup", () => act("cleanup", { index })));
    else card.append(element("p", "", "The original span is absent from the current reading."));
    contents.push(card);
  }
  if (item.optional || item.needs_decision) {
    const controls = element("div", "dialog-actions");
    controls.append(button("Edit reading", () => editReading()));
    if (["image", "figure"].includes(item.kind))
      controls.append(button("Describe figure", () => editReading(true)));
    if (item.optional || !item.text) controls.append(button("Omit from export", () => act("omit")));
    contents.push(controls);
  }
  if (item.history?.length) contents.push(historyPanel(item));
  showDialog("Compare readings", ...contents);
}
function editReading(describe = false, contextText = "") {
  const item = active()?.item;
  if (!item) return;
  const input = element("textarea", "reading-input");
  input.rows = describe ? 4 : 7;
  input.value = describe ? item.description || "" : item.text;
  const figure = ["image", "figure"].includes(item.kind);
  const annotation = figure && !describe ? element("textarea", "reading-input") : null;
  if (annotation) {
    annotation.rows = 4;
    annotation.value = item.description || "";
  }
  const preview = element("div", "candidate");
  const update = () => {
    preview.replaceChildren(element("div", "sample-label", "Preview"));
    if (describe) preview.append(element("div", "markdown", input.value || "No description entered."));
    else
      preview.append(
        markdown(input.value === item.text ? (item.preview ?? input.value) : input.value, item.kind),
      );
  };
  input.oninput = update;
  update();
  const content = [sourceReference(item, figure)];
  for (const issue of item.figure_issues || [])
    content.push(button("Resolve figure · " + issue.label, () => resolveFigure(item, issue)));
  if (figure) {
    if (describe && item.text) content.push(markdown(item.preview ?? item.text, item.kind));
    if (!describe) content.push(preview);
    const items = section().items;
    for (let i = items.indexOf(item) + 1; i < items.length; i++) {
      const caption = items[i];
      if (caption.included === false) continue;
      if (!isCaption(caption)) break;
      content.push(markdown(caption.preview ?? caption.text, caption.kind));
    }
  }
  if (contextText) {
    const context = element("div", "context-reading");
    context.append(
      element("div", "sample-label", "Related engine passage"),
      element("pre", "raw-text", contextText),
    );
    content.push(context);
  }
  content.push(field(describe ? "Reviewer description" : "Candidate Markdown", input));
  if (annotation) content.push(field("Reviewer description", annotation));
  if (!figure || describe) content.push(preview);
  content.push(
    button(
      describe ? "Save description" : "Save reading",
      () => {
        const changes = { text: input.value };
        if (annotation && (annotation.value !== (item.description || "") || !input.value))
          changes.description = annotation.value;
        return act(describe ? "describe" : "edit", changes);
      },
      "accent",
    ),
  );
  showDialog(describe ? "Describe figure" : "Edit reading", ...content);
  if (!describe) input.focus();
}
const reasonChoices = {
  table: ["Rows merged", "Column alignment", "Missing rows", "Incorrect value or unit"],
  display: ["Incorrect expression", "Missing symbols", "Incorrect equation number"],
  image: ["Missing figure", "Incorrect caption", "Plot data missing"],
  para: ["Missing text", "Scrambled text", "Reading order", "Incorrect value or unit"],
};
function reasonForm(kind) {
  const select = selectOptions(
    [...(reasonChoices[kind] || reasonChoices.para), "Other"].map((s) => [s, s]),
  );
  const note = element("textarea");
  note.rows = 2;
  return {
    fields: [field("Reason", select), field("Note (optional)", note)],
    reason: () => [select.value, note.value.trim()].filter(Boolean).join(" — "),
  };
}
function flagDialog(wholeSection) {
  const item = active()?.item;
  const reason = reasonForm(wholeSection ? "para" : item?.kind);
  const target = wholeSection ? section()?.title : kindLabel(item);
  const forceOCR = element("input");
  forceOCR.type = "checkbox";
  const forceChoice = field("Force OCR from the page image", forceOCR);
  forceChoice.classList.add("checkbox-field");
  showDialog(
    wholeSection ? "Flag section" : "Flag a problem",
    element("p", "", target + " · Request one reading from the next suitable engine."),
    ...reason.fields,
    forceChoice,
    element("p", "", "Use when the PDF’s text layer is garbled. The selected source is sent as an image to an OCR-capable engine."),
    button(
      "Flag & retry",
      () => {
        const data = { reason: reason.reason() };
        if (forceOCR.checked) data.force_ocr = true;
        if (wholeSection) data.item = undefined;
        act("retry", data, { after: wholeSection ? null : compareReadings });
      },
      "accent",
    ),
  );
}
function confirmAction(title, message, label, fn) {
  showDialog(title, element("p", "", message), button(label, fn, "accent"));
}
function sectionActions() {
  const owner = section(),
    i = model.sections.indexOf(owner);
  const choices = [button("Flag section & retry", () => flagDialog(true))];
  if (activeId && owner.items[0]?.id !== activeId)
    choices.push(
      button("Split before selected item", () =>
        confirmAction(
          "Split section",
          "Start a new section at the selected " + kindLabel(active().item).toLowerCase() + ".",
          "Split section",
          () => act("split"),
        ),
      ),
    );
  if (i < model.sections.length - 1)
    choices.push(
      button("Join with next section", () =>
        confirmAction(
          "Join sections",
          owner.title + " + " + model.sections[i + 1].title,
          "Join sections",
          () => act("join"),
        ),
      ),
    );
  if (i > 0) choices.push(button("Move section up", () => act("move", { direction: "up" })));
  if (i < model.sections.length - 1)
    choices.push(button("Move section down", () => act("move", { direction: "down" })));
  if (owner.status === "deferred") choices.push(button("Reopen section", () => act("reopen")));
  if (owner.retry_status) choices.push(element("p", "", owner.retry_status));
  options("Section actions", choices);
}
function itemActions() {
  const item = active()?.item;
  if (!item) return;
  const choices = [];
  if (["image", "figure"].includes(item.kind))
    choices.push(button("Describe figure", () => editReading(true)));
  choices.push(
    button("Place item on source PDF", () => beginDraw("locate")),
    button("Attach continuation region", () => beginDraw("append")),
  );
  const next = ordered[ordered.indexOf(active()) + 1]?.item;
  if (next)
    choices.push(
      button("Merge with next item", () => {
        const preview = element("div", "context-reading");
        preview.append(
          markdown(item.preview ?? item.text, item.kind),
          markdown(next.preview ?? next.text, next.kind),
        );
        showDialog(
          "Merge adjacent items",
          element("p", "", "Review these items together, including every contributing source region."),
          preview,
          button("Merge items", () => act("merge", { other: next.id }), "accent"),
        );
      }),
    );
  if (item.optional || !item.text) choices.push(button("Omit from export", () => act("omit")));
  if (item.history?.length)
    choices.push(
      button("Decision history", () => {
        const panel = historyPanel(item);
        panel.open = true;
        showDialog("Item history", panel);
      }),
    );
  options("Item actions", choices);
}

const regionKinds = [
  ["para", "Paragraph"],
  ["table", "Table"],
  ["display", "Equation"],
  ["image", "Figure"],
  ["heading", "Heading"],
];
function beginDraw(mode) {
  closeDialog();
  drawing = mode;
  $("pages").classList.add("drawing");
  $("drawing-guide").hidden = false;
  const label = {
    new: "Drag across the missing material.",
    locate: "Drag across this item’s source position.",
    append: "Drag across the continuation.",
  }[mode];
  $("drawing-guide").firstElementChild.textContent = label;
  $("pages").focus({ preventScroll: true });
}
function cancelDraw() {
  drag?.box.remove();
  drag = null;
  drawing = null;
  $("pages").classList.remove("drawing");
  $("drawing-guide").hidden = true;
}
function enterCoordinates() {
  const grid = element("div", "coord-grid"),
    inputs = [];
  for (const [label, value, min, max] of [
    ["Page", pageNumber, 1, model.pages.length],
    ["Left", "", 0, 1000],
    ["Top", "", 0, 1000],
    ["Right", "", 0, 1000],
    ["Bottom", "", 0, 1000],
  ]) {
    const input = element("input");
    input.type = "number";
    input.min = min;
    input.max = max;
    input.required = true;
    input.value = value;
    grid.append(field(label, input));
    inputs.push(input);
  }
  const error = element("p", "form-error");
  error.hidden = true;
  error.setAttribute("role", "alert");
  showDialog(
    "Enter region coordinates",
    element("p", "", "Measure from the top-left corner. Each page axis runs from 0 to 1000."),
    grid,
    error,
    button(
      "Preview region",
      () => {
        for (const input of inputs) if (!input.reportValidity()) return;
        const [page, ...bbox] = inputs.map((input) => input.valueAsNumber);
        if (!validBox(bbox)) {
          error.hidden = false;
          error.textContent = "Right and bottom must extend beyond left and top.";
          return;
        }
        gotoPage(page);
        regionDialog(page, bbox);
      },
      "accent",
    ),
  );
}
function regionDialog(page, bbox) {
  const mode = drawing;
  if (!mode) return;
  const scope = mode === "locate" ? section()?.title : section()?.title || "New section";
  const target = { page, bbox };
  const contents = [element("p", "", "Page " + page + " · " + scope)];
  const crop = sourceCrop(target);
  if (crop) contents.push(crop);
  if (mode === "new") {
    const type = selectOptions(regionKinds);
    contents.push(field("Missing material", type));
    const note = element("input");
    note.value = "Missing from extraction";
    contents.push(field("Retry reason", note));
    const controls = element("div", "dialog-actions");
    controls.append(
      button("Add region", () => act("region", { ...target, kind: type.value })),
      button(
        "Add & retry",
        () => {
          const reason = note.value.trim() || "Missing from extraction";
          act(
            "region",
            { ...target, kind: type.value },
            { after: () => act("retry", { reason }, { after: compareReadings }) },
          );
        },
        "accent",
      ),
    );
    contents.push(controls);
  } else if (mode === "locate") {
    const dest = selectOptions(model.sections.map((s) => [s.id, s.title]));
    dest.value = sectionId;
    contents.push(
      field("Place in section", dest),
      button("Save position", () => act("locate", { ...target, target_section: dest.value }), "accent"),
    );
  } else contents.push(button("Attach region", () => act("region", { ...target, append: true }), "accent"));
  showDialog(
    mode === "new" ? "Missing region" : mode === "locate" ? "Place item" : "Attach continuation",
    ...contents,
  );
}
function coord(event, node) {
  const rect = node.getBoundingClientRect();
  const scale = (x) => Math.min(1000, Math.max(0, Math.round(x * 1000)));
  return [scale((event.clientX - rect.left) / rect.width), scale((event.clientY - rect.top) / rect.height)];
}
function rectOf(a, b) {
  return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
}
$("pages").addEventListener("pointerdown", (event) => {
  if (!drawing || event.button !== 0) return;
  const page = event.target.closest(".source-page");
  if (!page) return;
  event.preventDefault();
  drag?.box.remove();
  const box = element("div", "draw-box");
  page.append(box);
  drag = { page, box, start: coord(event, page), pointer: event.pointerId };
  page.setPointerCapture(event.pointerId);
  position(box, rectOf(drag.start, drag.start));
});
$("pages").addEventListener("pointermove", (event) => {
  if (drag?.pointer === event.pointerId) position(drag.box, rectOf(drag.start, coord(event, drag.page)));
});
$("pages").addEventListener("pointerup", (event) => {
  if (!drag || drag.pointer !== event.pointerId) return;
  const bbox = rectOf(drag.start, coord(event, drag.page)),
    page = Number(drag.page.dataset.page);
  drag.page.releasePointerCapture(event.pointerId);
  drag.box.remove();
  drag = null;
  if (bbox[2] - bbox[0] < 2 || bbox[3] - bbox[1] < 2) {
    announce("Drag to select a larger region.");
    return;
  }
  regionDialog(page, bbox);
});
$("pages").addEventListener("pointercancel", () => {
  drag?.box.remove();
  drag = null;
});
$("dialog").addEventListener("close", () => {
  // A new drawing can start from a dialog just as its close event is queued.
  if (
    drawing &&
    ["Missing region", "Place item", "Attach continuation"].includes($("dialog-title").textContent)
  )
    cancelDraw();
});
function setSourcePage(number) {
  centeredBox = null;
  pageNumber = number;
  $("page-number").value = pageNumber;
  sourceScrollTop = $("pages").scrollTop;
  sourceScrollLeft = $("pages").scrollLeft;
}
function gotoPage(number) {
  const node = pageNodes.get(Number(number));
  if (!node) return;
  const pages = $("pages"),
    top = node.getBoundingClientRect().top - pages.getBoundingClientRect().top + pages.scrollTop;
  pages.scrollTop = top - 10;
  setSourcePage(Number(number));
}
let pageScroll = false;
$("pages").addEventListener(
  "scroll",
  () => {
    if (pageScroll) return;
    pageScroll = true;
    requestAnimationFrame(() => {
      pageScroll = false;
      const pages = $("pages");
      if (pages.scrollTop === sourceScrollTop) return;
      // Manual exploration resumes page tracking until another item is explicitly centered.
      sourceScrollTop = null;
      const y = pages.getBoundingClientRect().top + pages.clientHeight / 2;
      let candidate = null;
      for (const [num, node] of pageNodes) {
        const rect = node.getBoundingClientRect();
        if (rect.bottom >= y) {
          candidate = num;
          break;
        }
      }
      if (candidate) {
        pageNumber = candidate;
        if (document.activeElement !== $("page-number")) $("page-number").value = candidate;
      }
    });
  },
  { passive: true },
);
// The PDF follows the reading column in one direction. Programmatic item navigation
// records its resulting scroll offset so its queued scroll event cannot switch items.
function followReading(scrollDelta = 0) {
  if (!linkedScroll || drawing || busy || $("dialog").open || !ordered.length) return;
  const paper = $("paper"),
    rect = paper.getBoundingClientRect();
  const y = rect.top + readingPosition(paper, paper.scrollTop, true) - paper.scrollTop;
  const bounds = (index) => itemNodes.get(ordered[index].item.id).node.getBoundingClientRect();
  // Find the first item that extends below the reading line, then resolve inter-item gaps.
  let low = 0,
    high = ordered.length - 1;
  while (low < high) {
    const mid = Math.floor((low + high) / 2);
    if (bounds(mid).bottom < y) low = mid + 1;
    else high = mid;
  }
  if (low > 0 && y - bounds(low - 1).bottom < bounds(low).top - y) low--;
  // A click can select a visible item above or below the reading line.
  // Keep it until scrolling reaches another item in the user's direction.
  const current = ordered.indexOf(active());
  if (current >= 0) {
    if (scrollDelta > 0) low = Math.max(low, current);
    if (scrollDelta < 0) low = Math.min(low, current);
  }
  const item = ordered[low].item;
  if (item.id !== activeId || !sourceAligned()) {
    activate(item.id, { source: true });
  }
}
let readingScrollFrame = 0;
$("paper").addEventListener(
  "scroll",
  () => {
    if (readingScrollFrame) return;
    readingScrollFrame = requestAnimationFrame(() => {
      readingScrollFrame = 0;
      const top = $("paper").scrollTop;
      const delta = top - readingScrollTop;
      if (!delta) return;
      readingScrollTop = top;
      followReading(delta);
    });
  },
  { passive: true },
);
$("link-scroll").onclick = () => {
  linkedScroll = !linkedScroll;
  $("link-scroll").setAttribute("aria-pressed", String(linkedScroll));
  if (linkedScroll) followReading();
};

function setZoom(newZoom) {
  const pages = $("pages"),
    oldHeight = pages.scrollHeight,
    oldTop = pages.scrollTop,
    box = sourceAligned() && centeredBox?.isConnected ? centeredBox : null;
  zoom = Math.max(0.5, Math.min(4, Math.round(newZoom * 100) / 100));
  pages.style.setProperty("--page-zoom", zoom);
  $("zoom-fit").textContent = zoom === 1 ? "Fit" : Math.round(zoom * 100) + "%";
  const newHeight = pages.scrollHeight;
  if (box) showSourceBox(box);
  else if (oldHeight > 0) pages.scrollTop = (oldTop * newHeight) / oldHeight;
  $("zoom-in").disabled = zoom >= 4;
  $("zoom-out").disabled = zoom <= 0.5;
}
function setRaw(value) {
  if (!model || raw === value) return;
  const bounds = currentNode()?.getBoundingClientRect(),
    paper = $("paper");
  const wasVisible =
    bounds &&
    bounds.bottom >= paper.getBoundingClientRect().top &&
    bounds.top < paper.getBoundingClientRect().bottom;
  raw = value;
  $("raw").setAttribute("aria-pressed", String(raw));
  $("rendered").setAttribute("aria-pressed", String(!raw));
  renderPaper();
  updateSelection(null);
  if (wasVisible) scrollToActiveReading();
  readingScrollTop = paper.scrollTop;
}
function neighbor(step) {
  const idx = ordered.indexOf(active());
  if (ordered[idx + step])
    activate(ordered[idx + step].item.id, { source: true, reading: true, focus: true });
}
function exportLink(label, filename) {
  const url = "/export/" + filename,
    anchor = link(label, url);
  anchor.onclick = async (event) => {
    event.preventDefault();
    if (anchor.getAttribute("aria-busy") === "true") return;
    anchor.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(url);
      if (!response.ok) {
        const body = await response.json();
        throw Error(body.error || "Export failed.");
      }
      const blobUrl = URL.createObjectURL(await response.blob());
      const download = document.createElement("a");
      download.href = blobUrl;
      download.download = filename;
      document.body.append(download);
      download.click();
      download.remove();
      setTimeout(() => URL.revokeObjectURL(blobUrl), 30000);
      $("dialog-body").querySelector(".form-error")?.remove();
    } catch (err) {
      const alert = element("p", "form-error", err.message);
      alert.setAttribute("role", "alert");
      $("dialog-body").querySelector(".form-error")?.remove();
      $("dialog-body").append(alert);
    } finally {
      anchor.removeAttribute("aria-busy");
    }
  };
  return anchor;
}
function resolveFigure(item, issue) {
  activate(item.id, { source: true, reading: true });
  const target = { section: sectionId, item: item.id, revision: model.revision, field: issue.field, offset: issue.offset };
  const file = element("input");
  file.type = "file";
  file.accept = "image/png,image/jpeg,image/gif,image/webp,image/bmp";
  const description = element("textarea", "reading-input");
  description.rows = 3;
  if (["image", "figure"].includes(item.kind) && issue.field === "text")
    description.value = item.description || "";
  const alert = element("p", "form-error");
  alert.setAttribute("role", "alert");
  showDialog("Resolve figure",
    sourceReference(item, true),
    element("p", "", issue.label + " · " + issue.url),
    field("Local image file", file),
    button("Use local image", async () => {
      const image = file.files[0];
      if (!image) { alert.textContent = "Choose a local image file."; return; }
      if (image.size > 64 * 1024 * 1024) { alert.textContent = "Choose an image of 64 MiB or less."; return; }
      try {
        const bitmap = await createImageBitmap(image);
        bitmap.close();
      } catch {
        alert.textContent = "The browser could not read this image. Choose a PNG, JPEG, GIF, WebP or BMP.";
        return;
      }
      return act("resolve_figure", { ...target, choice: "file" }, { file: image });
    }),
    field("Replacement description", description),
    button("Use description instead of image", () => {
      if (!description.value.trim()) { alert.textContent = "Enter a replacement description."; return; }
      return act("resolve_figure", { ...target, choice: "description", description: description.value });
    }), alert);
}
function exportDialog() {
  if (!model) return;
  const choices = [exportLink("Download draft Markdown", "draft.md")];
  const missing = [];
  for (const s of model.sections) {
    for (const [index, item] of s.items.entries()) {
      for (const issue of item.figure_issues || [])
        missing.push(button("Resolve " + issue.label + " · " + s.title + " · Item " + (index + 1),
          () => resolveFigure(item, issue)));
    }
  }
  if (missing.length) {
    choices.push(element("p", "", "Choose a local image or a description for each figure before downloading a reviewed copy."),
      ...missing);
  } else if (model.sections.length && model.sections.every((s) => s.status === "approved")) {
    choices.push(
      exportLink("Download reviewed Markdown", "reviewed.md"),
      exportLink("Download reviewed Markdown with figures (.zip)", "reviewed.zip"),
    );
  } else
    choices.push(element("p", "", "Approve all sections to export reviewed Markdown with its figures."));
  options("Export document", choices);
}
function help() {
  const list = element("dl", "shortcuts");
  for (const [label, keys] of [
    ["Next / previous item", "J / K"],
    ["Edit selected excerpt", "Enter"],
    ["Delete selected excerpt", "Delete"],
    ["Undo last saved review change", "Ctrl + Z"],
    ["Next / previous source page", "Alt + ↓ / ↑"],
    ["Toggle rendered and raw", "R"],
    ["Compare readings", "C"],
    ["Flag selected item", "F"],
    ["Cancel a region or dialog", "Esc"],
  ]) {
    const dd = element("dd");
    dd.append(element("kbd", "", keys));
    list.append(element("dt", "", label), dd);
  }
  showDialog("Keyboard shortcuts", list);
}
$("help").onclick = help;
$("export").onclick = exportDialog;
$("compare").onclick = compareReadings;
$("edit").onclick = () => editReading();
$("retry").onclick = () => flagDialog(false);
$("item-actions").onclick = itemActions;
$("section-actions").onclick = sectionActions;
$("section-issues").onclick = () => showIssues(section());
$("approve").onclick = () => {
  const owner = section();
  if (!owner) return;
  if (owner.status === "approved") return act("reopen");
  if (owner.items.some(needsReview)) return showIssues(owner);
  return act("approve", {}, { advance: true });
};
$("defer").onclick = () => act("defer", {}, { advance: true });
$("mark").onclick = () => beginDraw("new");
$("cancel-draw").onclick = cancelDraw;
$("coordinates").onclick = enterCoordinates;
$("raw").onclick = () => setRaw(true);
$("rendered").onclick = () => setRaw(false);
$("prev-page").onclick = () => gotoPage(pageNumber - 1);
$("next-page").onclick = () => gotoPage(pageNumber + 1);
$("page-number").onchange = () => {
  gotoPage(Math.max(1, Math.min(model.pages.length, Number($("page-number").value) || 1)));
};
$("zoom-in").onclick = () => setZoom(zoom + 0.25);
$("zoom-out").onclick = () => setZoom(zoom - 0.25);
$("zoom-fit").onclick = () => setZoom(1);
const narrowOutline = matchMedia("(max-width: 1150px)");
const workbench = document.querySelector(".workbench");
const outlinePref = "pdfextract.hideSections";
try {
  workbench.classList.toggle("compact-outline", localStorage.getItem(outlinePref) === "true");
} catch { /* The reader also works when the browser disables preference storage. */ }
function setDrawer(open) {
  $("outline").classList.toggle("shown", narrowOutline.matches && open);
  const visible = narrowOutline.matches ? open : !workbench.classList.contains("compact-outline");
  $("show-outline").setAttribute("aria-expanded", String(visible));
}
function toggleOutline(open) {
  if (!narrowOutline.matches) {
    const item = currentNode()?.getBoundingClientRect();
    const pane = $("paper").getBoundingClientRect();
    const visible = item && item.bottom > pane.top && item.top < pane.bottom;
    const following = linkedScroll && sourceAligned();
    const sourceBox = boxes.get(activeId)?.includes(centeredBox) ? centeredBox : null;
    workbench.classList.toggle("compact-outline", !open);
    if (visible && !drawing) activate(activeId, { reading: true, source: following, sourceBox });
    try { localStorage.setItem(outlinePref, String(!open)); } catch { /* Use this tab's preference. */ }
  }
  setDrawer(open);
  const target = open ? outlineRows.get(sectionId) || $("hide-outline") : $("show-outline");
  target.focus({ preventScroll: true });
}
narrowOutline.addEventListener("change", () => setDrawer(false));
setDrawer(false);
$("show-outline").onclick = () => toggleOutline(true);
$("hide-outline").onclick = () => toggleOutline(false);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && $("dialog").open && $("dialog").classList.contains("docked")) {
    event.preventDefault();
    closeDialog();
    currentNode()?.focus({ preventScroll: true });
    return;
  }
  if (event.defaultPrevented || event.isComposing || $("dialog").open || event.metaKey || !model) return;
  if (event.key === "Escape" && !event.ctrlKey) {
    cancelDraw();
    if ($("outline").classList.contains("shown")) toggleOutline(false);
    return;
  }
  const target = event.target;
  if (target.closest("input,textarea,select") || target.isContentEditable || drawing || busy) return;
  if (event.ctrlKey) {
    const undo = model.last_undo;
    const undoKey = event.key.toLowerCase() === "z" ||
      (event.code === "KeyZ" && /[^\x00-\x7F]/.test(event.key) && event.key.length === 1);
    if (undo && !event.shiftKey && !event.altKey && undoKey) {
      event.preventDefault();
      if (!event.repeat) act("undo", { item: undo.item, section: undo.section });
    }
    return;
  }
  if (event.altKey && ["ArrowUp", "ArrowDown"].includes(event.key)) {
    event.preventDefault();
    gotoPage(pageNumber + (event.key === "ArrowDown" ? 1 : -1));
    return;
  }
  if (event.altKey) return;
  const readingFocus = target === document.body || target.closest(".reading");
  if (readingFocus && !target.closest("button,a[href],summary") && active() &&
      !event.shiftKey && ["Delete", "Enter"].includes(event.key)) {
    event.preventDefault();
    if (!event.repeat) {
      if (event.key === "Delete") act("delete_item");
      else editReading();
    }
    return;
  }
  if (
    !event.shiftKey && ["ArrowDown", "ArrowUp"].includes(event.key) &&
    readingFocus
  ) {
    event.preventDefault();
    neighbor(event.key === "ArrowDown" ? 1 : -1);
    return;
  }
  const fn = {
    j: () => neighbor(1),
    k: () => neighbor(-1),
    r: () => setRaw(!raw),
    c: compareReadings,
    f: () => {
      if (active()) flagDialog(false);
    },
    "?": help,
  }[event.key.toLowerCase()];
  if (fn) {
    event.preventDefault();
    fn();
  }
});
$("prev-item").onclick = () => neighbor(-1);
$("next-item").onclick = () => neighbor(1);
let readingSize = 100;
$("type-size").onclick = () => {
  const optionsList = [85, 100, 115, 130, 150].map((size) =>
    button(size + "%" + (size === readingSize ? " · Current" : ""), () => {
      readingSize = size;
      document.body.style.setProperty("--reading-scale", size / 100);
      closeDialog();
      scrollToActiveReading();
    }),
  );
  options("Reading text size", optionsList);
};
let splitPercent = 49;
const divider = $("pane-divider");
function resizePanes(value) {
  splitPercent = Math.round(Math.max(25, Math.min(75, value)));
  document.querySelector(".workbench").style.setProperty("--source-fr", splitPercent + "fr");
  document.querySelector(".workbench").style.setProperty("--reading-fr", 100 - splitPercent + "fr");
  divider.setAttribute("aria-valuenow", splitPercent);
}
divider.onpointerdown = (event) => {
  if (event.button === 0) {
    event.preventDefault();
    divider.setPointerCapture(event.pointerId);
  }
};
divider.onpointermove = (event) => {
  if (!divider.hasPointerCapture(event.pointerId)) return;
  const left = document.querySelector(".source").getBoundingClientRect().left;
  const right = document.querySelector(".reading").getBoundingClientRect().right;
  resizePanes((100 * (event.clientX - left)) / (right - left));
};
divider.onpointerup = (event) => {
  if (divider.hasPointerCapture(event.pointerId)) divider.releasePointerCapture(event.pointerId);
};
divider.ondblclick = () => resizePanes(49);
divider.onkeydown = (event) => {
  if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
    event.preventDefault();
    resizePanes(
      event.key === "Home"
        ? 25
        : event.key === "End"
          ? 75
          : splitPercent + (event.key === "ArrowLeft" ? -3 : 3),
    );
  }
};
async function start() {
  try {
    refresh(await loadReview());
  } catch (err) {
    $("title").textContent = "Review unavailable";
    $("paper").replaceChildren(element("p", "shell-note", err.message), button("Try again", start));
  }
}
start();
