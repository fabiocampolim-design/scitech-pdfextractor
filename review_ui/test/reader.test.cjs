// SPDX-License-Identifier: Apache-2.0
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const { existsSync } = require("node:fs");
const { readFile } = require("node:fs/promises");
const http = require("node:http");
const path = require("node:path");
const { chromium } = require("playwright-core");

const root = path.resolve(__dirname, "..");
const pixel = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAIAAAADCAIAAAA2iEnWAAAAFUlEQVR4nGP8//8/AwMDEwMDA4ICADkbAwP+wj6MAAAAAElFTkSuQmCC",
  "base64",
);
const place = [{ page: 1, bbox: [110, 120, 810, 210] }];
const paper = {
  title: "Measurement of a spectral line",
  sha256: "abcdef",
  run_id: "sample",
  engine: "mineru",
  revision: 1,
  pages: [
    { number: 1, width: 600, height: 800 },
    { number: 2, width: 600, height: 800 },
  ],
  sections: [
    {
      id: "s1",
      title: "Measurement",
      status: "pending",
      items: [
        {
          id: "intro",
          kind: "para",
          text: "An **important** mass $m_e$. See Fig. 1.",
          engine: "mineru",
          locations: place,
          alternatives: {},
        },
        {
          id: "eq",
          kind: "display",
          text: "$$\nE = \\frac{h c}{\\lambda}\n$$",
          engine: "mineru",
          locations: place,
          alternatives: { marker: "$$E=mc^2$$" },
          validation: { status: "unavailable" },
        },
        {
          id: "tab",
          kind: "table",
          text: "<table><tr><td rowspan='2'>wavelength</td><td>nm</td></tr></table>",
          engine: "mineru",
          locations: place,
        },
        {
          id: "fig",
          kind: "figure",
          text: "![Spectrum](assets/spectrum.png)",
          preview: "![Spectrum](/asset/fig.png)",
          locations: place,
          engine: "mineru",
        },
      ],
    },
    {
      id: "s2",
      title: "Discussion",
      status: "pending",
      items: [
        {
          id: "extra",
          kind: "para",
          text: "## Discussion\n\n<img src='https://example.invalid/unwanted.png'> <a href='https://example.invalid/out'>link</a>",
          engine: "quick",
          locations: [],
        },
      ],
    },
  ],
};
let server, browser, url;

before(async () => {
  server = http.createServer(async (req, res) => {
    if (req.url === "/api/review") {
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify(paper));
      return;
    }
    if (/^\/(page|asset)\//.test(req.url)) {
      res.setHeader("Content-Type", "image/png");
      res.end(pixel);
      return;
    }
    const filename = req.url === "/" ? "index.html" : req.url.replace(/^\/static\//, "");
    const mime = {
      ".html": "text/html",
      ".js": "text/javascript",
      ".css": "text/css",
      ".woff2": "font/woff2",
    };
    try {
      const data = await readFile(path.join(root, filename));
      res.setHeader("Content-Type", mime[path.extname(filename)] || "application/octet-stream");
      res.end(data);
    } catch {
      res.writeHead(404).end();
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  url = "http://127.0.0.1:" + server.address().port;
  const executablePath =
    process.env.CHROME_BIN ||
    ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"].find(existsSync);
  browser = await chromium.launch({ executablePath });
});
after(async () => {
  await browser?.close();
  server?.closeAllConnections();
  await new Promise((resolve) => server?.close(resolve));
});

function navigationPaper() {
  const data = structuredClone(paper);
  for (const [s, section] of data.sections.entries()) {
    section.items = Array.from({ length: 10 }, (_, n) => ({
      id: `s${s + 1}-${n}`,
      kind: "para",
      text: (`Reading ${n + 1} on page ${s + 1}. `).repeat(18),
      locations: [{ page: s + 1, bbox: [660, 70 + 80 * n, 830, 110 + 80 * n] }],
      engine: "mineru",
    }));
  }
  return data;
}

async function waitForScrollFrames(page) {
  await page.evaluate(() => new Promise((done) =>
    requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(done))),
  ));
}

test("each excerpt has up, down and delete controls, and keyboard users tab through only the selected excerpt", async () => {
  const page = await browser.newPage({ viewport: { width: 375, height: 800 } });
  try {
    await page.goto(url);
    const row = page.locator(".read-item");
    await row.first().waitFor();
    for (const label of ["Move excerpt up", "Move excerpt down", "Delete excerpt"]) {
      const buttons = row.getByRole("button", { name: label, exact: true });
      assert.equal(await buttons.count(), 5, label);
      assert.ok((await buttons.nth(1).getAttribute("title")).startsWith(label));
    }
    assert.ok(await row.first().getByRole("button", { name: "Move excerpt up" }).isDisabled());
    assert.ok(await row.last().getByRole("button", { name: "Move excerpt down" }).isDisabled());
    const inaccessible = await row.locator("button").evaluateAll((nodes) =>
      nodes.filter((b) => (b.tabIndex >= 0) !== b.closest("article").matches(".selected")).length);
    assert.equal(inaccessible, 0);
    await row.first().focus();
    await page.keyboard.press("Tab");
    assert.equal(await page.locator(":focus").getAttribute("aria-label"), "Move excerpt down");
    await page.keyboard.press("ArrowDown");
    assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "eq");
    await page.getByRole("button", { name: "Raw", exact: true }).click();
    assert.equal(await row.locator("button").count(), 15);
  } finally {
    await page.close();
  }
});

test("moving an unselected excerpt down across a section then back up follows the same excerpt and PDF region", async () => {
  const data = structuredClone(paper);
  const [first, second] = data.sections;
  const fig = first.items.at(-1);
  fig.locations = [{ page: 2, bbox: [90, 125, 700, 220] }];
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  try {
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    const figure = page.locator("[data-item-id='fig']");
    await page.goto(url);
    await figure.waitFor();
    for (const [direction, owner, order] of [
      ["down", "s1", ["intro", "eq", "tab", "extra", "fig"]],
      ["up", "s2", ["intro", "eq", "tab", "fig", "extra"]],
    ]) {
      const control = figure.getByRole("button", { name: "Move excerpt " + direction });
      assert.equal(await control.count(), 1);
      await page.route("**/api/action", (route) => {
        if (direction === "down") second.items.push(first.items.pop());
        else second.items.unshift(second.items.pop());
        data.revision++;
        return route.fulfill({ json: data });
      }, { times: 1 });
      const request = page.waitForRequest("**/api/action");
      const revision = data.revision;
      await control.click();
      assert.deepEqual((await request).postDataJSON(), { revision, action: "move_item", section: owner, item: "fig", direction });
      await page.waitForFunction((expected) =>
        Array.from(document.querySelectorAll(".read-item"), (n) => n.dataset.itemId).join() === expected.join(), order);
      assert.equal(await figure.getAttribute("aria-current"), "true");
      assert.equal(await page.locator(".page-box.selected").getAttribute("aria-label"), "Figure on page 2");
      assert.equal(await page.locator("#page-number").inputValue(), "2");
    }
  } finally {
    await page.close();
  }
});

test("deleting the last excerpt of a section selects its next neighbor without resetting the reading position", async () => {
  const data = navigationPaper();
  const page = await browser.newPage({ viewport: { width: 1400, height: 720 } });
  try {
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.route("**/api/action", (route) => {
      data.sections[0].items.pop();
      data.last_deleted = { id: "s1-9", section: "s1" };
      data.revision++;
      return route.fulfill({ json: data });
    });
    await page.goto(url);
    await page.locator(".read-item.selected").waitFor();
    const remove = page.locator("[data-item-id='s1-9']").getByRole("button", { name: "Delete excerpt" });
    assert.equal(await remove.count(), 1);
    await remove.scrollIntoViewIfNeeded();
    await waitForScrollFrames(page);
    const top = await page.locator("#paper").evaluate((node) => node.scrollTop);
    const request = page.waitForRequest("**/api/action");
    await remove.click();
    assert.deepEqual((await request).postDataJSON(), { action: "delete_item", item: "s1-9", section: "s1", revision: 1 });
    await remove.waitFor({ state: "detached" });
    await waitForScrollFrames(page);
    assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "s2-0");
    assert.equal(await page.locator("#page-number").inputValue(), "2");
    assert.equal(await page.locator("#paper").evaluate((n) => n.scrollTop), top);
  } finally {
    await page.close();
  }
});

test("the last excerpt can be recovered from the empty reader after a reload", async () => {
  const data = structuredClone(paper), original = data.sections[0].items[0];
  data.sections = [data.sections[0]];
  data.sections[0].items = [];
  data.last_deleted = { id: original.id, section: "s1" };
  const page = await browser.newPage({ viewport: { width: 320, height: 700 } });
  try {
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.route("**/api/action", (route) => {
      data.sections[0].items.push(original);
      data.last_deleted = null;
      data.revision++;
      return route.fulfill({ json: data });
    });
    await page.goto(url);
    await page.getByText("This section has no candidate text.").waitFor();
    const undo = page.getByRole("button", { name: "Undo delete" });
    assert.equal(await undo.isVisible(), true);
    const bounds = await undo.boundingBox();
    assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 320);
    const request = page.waitForRequest("**/api/action");
    await undo.click();
    assert.deepEqual((await request).postDataJSON(), { action: "restore_item", item: "intro", section: "s1", revision: 1 });
    await page.locator(".read-item.selected").waitFor();
    assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "intro");
    assert.equal(await undo.isVisible(), false);
  } finally {
    await page.close();
  }
});

test("Delete removes the selected excerpt once per press and Ctrl+Z restores the last one in an empty reader", async () => {
  const data = structuredClone(paper);
  const section = data.sections[0];
  data.sections = [section];
  section.items = section.items.slice(0, 2);
  const deleted = [], requests = [];
  const page = await browser.newPage();
  try {
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.route("**/api/action", (route) => {
      const payload = route.request().postDataJSON();
      requests.push(payload);
      if (payload.action === "delete_item") {
        const at = section.items.findIndex((item) => item.id === payload.item);
        deleted.push(section.items.splice(at, 1)[0]);
      } else if (payload.action === "undo") section.items.unshift(deleted.pop());
      data.last_deleted = deleted.length ? { id: deleted.at(-1).id, section: "s1" } : null;
      data.last_undo = deleted.length ? { action: "delete_item", item: deleted.at(-1).id, section: "s1" } : null;
      data.revision++;
      return route.fulfill({ json: data });
    });
    await page.goto(url);
    await page.locator("[data-item-id='eq']").click();
    await page.keyboard.down("Delete");
    const intro = page.locator("[data-item-id='intro'].selected");
    await intro.waitFor({ timeout: 2000 });
    await page.keyboard.down("Delete");
    await page.keyboard.up("Delete");
    await waitForScrollFrames(page);
    assert.equal(await intro.count(), 1, "holding Delete must leave the next excerpt in place");
    await page.keyboard.press("Delete");
    await page.getByText("This section has no candidate text.").waitFor({ timeout: 2000 });
    await page.keyboard.press("Control+z");
    await intro.waitFor({ timeout: 2000 });
    assert.deepEqual(requests, [
      { action: "delete_item", item: "eq", section: "s1", revision: 1 },
      { action: "delete_item", item: "intro", section: "s1", revision: 2 },
      { action: "undo", item: "intro", section: "s1", revision: 3 },
    ]);
  } finally {
    await page.close();
  }
});

test("Enter edits the selected excerpt and leaves text editing and native controls in charge", async () => {
  for (const width of [1400, 640]) {
    const page = await browser.newPage({ viewport: { width, height: 800 } });
    try {
      const data = structuredClone(paper);
      data.last_undo = { action: "edit", item: "intro", section: "s1" };
      await page.route("**/api/review", (route) => route.fulfill({ json: data }));
      const actions = [];
      page.on("request", (req) => {
        if (req.url().endsWith("/api/action")) actions.push(req.postDataJSON());
      });
      await page.goto(url);
      const raw = page.getByRole("button", { name: "Raw", exact: true });
      await raw.press("Enter");
      assert.equal(await raw.getAttribute("aria-pressed"), "true");
      const selected = page.locator("[data-item-id='eq']");
      await selected.click();
      await page.keyboard.press("Control+Enter");
      await page.keyboard.press("Shift+Delete");
      await page.keyboard.press("Control+Shift+z");
      assert.equal(await page.locator("dialog[open]").count(), 0);
      await page.keyboard.press("Enter");
      const input = page.getByLabel("Candidate Markdown");
      await input.waitFor({ timeout: 2000 });
      assert.equal(await input.inputValue(), data.sections[0].items[1].text);
      assert.equal(await input.evaluate((node) => node === document.activeElement), true);
      await input.press("Control+End");
      await input.press("Enter");
      assert.ok((await input.inputValue()).endsWith("\n"));
      await input.press("Control+z");
      assert.equal(await input.inputValue(), data.sections[0].items[1].text);
      await input.press("Control+Home");
      await input.press("Delete");
      assert.equal(await input.inputValue(), data.sections[0].items[1].text.slice(1));
      await page.getByRole("button", { name: "Close dialog" }).click();
      const pages = page.locator("#pages");
      await pages.press("Delete");
      await page.getByLabel("PDF page number").press("Control+z");
      await pages.press("Enter");
      assert.equal(await page.locator("dialog[open]").count(), 0);
      await selected.evaluate((node) => { node.contentEditable = "plaintext-only"; });
      await selected.press("End");
      await selected.press("Enter");
      await selected.press("Delete");
      await selected.press("Control+z");
      assert.equal(await page.locator("dialog[open]").count(), 0);
      assert.deepEqual(actions, []);
    } finally {
      await page.close();
    }
  }
});

test("Ctrl undo follows the labelled Z on Latin layouts and physical Z on non-Latin layouts", async () => {
  const data = structuredClone(paper);
  data.last_undo = { action: "edit", item: "intro", section: "s1" };
  const page = await browser.newPage();
  try {
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    const actions = [];
    await page.route("**/api/action", (route) => {
      actions.push(route.request().postDataJSON());
      data.revision++;
      return route.fulfill({ json: data });
    });
    await page.goto(url);
    await page.locator("[data-item-id='intro']").click();
    for (const key of ["y", "w", ";"]) {
      await page.evaluate((key) => document.body.dispatchEvent(new KeyboardEvent("keydown", {
        key, code: "KeyZ", ctrlKey: true, bubbles: true,
      })), key);
    }
    await page.waitForTimeout(100);
    assert.deepEqual(actions, []);
    await page.evaluate(() => document.body.dispatchEvent(new KeyboardEvent("keydown", {
      key: "z", code: "KeyY", ctrlKey: true, bubbles: true,
    })));
    await page.waitForTimeout(100);
    assert.equal(actions.length, 1);
    await page.evaluate(() => document.body.dispatchEvent(new KeyboardEvent("keydown", {
      key: "я", code: "KeyZ", ctrlKey: true, bubbles: true,
    })));
    await page.waitForTimeout(100);
    assert.deepEqual(actions, [
      { action: "undo", item: "intro", section: "s1", revision: 1 },
      { action: "undo", item: "intro", section: "s1", revision: 2 },
    ]);
  } finally {
    await page.close();
  }
});

test("Ctrl+Z returns to the changed excerpt and preserves a selection made while undo was pending", async () => {
  const data = structuredClone(paper);
  data.last_undo = { action: "edit", item: "extra", section: "s2" };
  const page = await browser.newPage({ viewport: { width: 1400, height: 800 } });
  try {
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    const intro = page.locator("[data-item-id='intro']");
    await intro.click();
    await page.route("**/api/action", (route) => {
      data.sections[1].items[0].text = "Before editing";
      data.last_undo = { action: "choose", item: "intro", section: "s1" };
      data.revision++;
      return route.fulfill({ json: data });
    }, { times: 1 });
    await page.locator("#edit").press("Control+z");
    await page.locator(".selected[data-item-id='extra']").getByText("Before editing").waitFor({ timeout: 2000 });
    let finish;
    const pending = new Promise((resolve) => { finish = resolve; });
    await page.route("**/api/action", async (route) => {
      await pending;
      data.sections[0].items[0].text = "Original reading";
      data.last_undo = null;
      data.revision++;
      await route.fulfill({ json: data });
    });
    const request = page.waitForRequest("**/api/action", { timeout: 2000 });
    await page.locator("#pages").press("Control+z");
    await request;
    await page.locator("[data-item-id='tab']").click();
    finish();
    await intro.getByText("Original reading").waitFor({ timeout: 2000 });
    assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "tab");
  } finally {
    await page.close();
  }
});

test("a pending excerpt deletion preserves a newer selection", async () => {
  const data = structuredClone(paper);
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  try {
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    let release;
    const pending = new Promise((resolve) => { release = resolve; });
    await page.route("**/api/action", async (route) => {
      await pending;
      data.sections[0].items.splice(1, 1);
      data.last_deleted = { id: "eq", section: "s1" };
      data.revision++;
      await route.fulfill({ json: data });
    });
    await page.goto(url);
    await page.locator(".read-item.selected").waitFor();
    const remove = page.locator("[data-item-id='eq']").getByRole("button", { name: "Delete excerpt" });
    assert.equal(await remove.count(), 1);
    const request = page.waitForRequest("**/api/action");
    await remove.click();
    await request;
    await page.locator("[data-item-id='fig']").click();
    release();
    await remove.waitFor({ state: "detached" });
    assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "fig");
    assert.equal(await page.locator(".page-box.selected").getAttribute("aria-label"), "Figure on page 1");
  } finally {
    await page.close();
  }
});

test("reading arrows and held keys step through each item across sections while PDF arrows scroll", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 720 } });
  try {
    const data = navigationPaper();
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    await page.locator(".read-item.selected").waitFor();
    await page.locator("#paper").focus();
    for (let n = 0; n < 10; n++) await page.keyboard.down("ArrowDown");
    await page.keyboard.up("ArrowDown");
    await waitForScrollFrames(page);
    const selected = page.locator(".read-item.selected");
    assert.equal(await selected.getAttribute("data-item-id"), "s2-0");
    assert.equal(await selected.evaluate((node) => node === document.activeElement), true);
    assert.equal(await page.locator("#page-number").inputValue(), "2");
    assert.equal(await page.locator(".source-page:has(.page-box.selected)").getAttribute("data-page"), "2");
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("k");
    await page.keyboard.press("j");
    await waitForScrollFrames(page);
    assert.equal(await selected.getAttribute("data-item-id"), "s1-9");
    assert.equal(await page.locator("#page-number").inputValue(), "1");
    const source = page.locator("#pages");
    await source.locator(".page-box.selected").click();
    assert.equal(await source.evaluate((node) => node.contains(document.activeElement)), true);
    const top = await source.evaluate((node) => node.scrollTop);
    await page.keyboard.press("ArrowUp");
    await page.waitForFunction((prev) => document.querySelector("#pages").scrollTop < prev, top);
    assert.equal(await selected.getAttribute("data-item-id"), "s1-9");
  } finally {
    await page.close();
  }
});

test("downward wheel movement after a section jump keeps the same reading and PDF in view", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 720 } });
  try {
    const data = navigationPaper();
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    await page.getByRole("navigation", { name: "Sections" }).getByRole("button", { name: /Discussion/ }).click();
    const reader = page.locator("#paper");
    await reader.hover();
    const top = await reader.evaluate((node) => node.scrollTop);
    await page.mouse.wheel(0, 14);
    await page.waitForFunction((prev) => document.querySelector("#paper").scrollTop > prev, top);
    await waitForScrollFrames(page);
    assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "s2-0");
    assert.equal(await page.locator("#page-number").inputValue(), "2");
    await page.mouse.wheel(0, 300);
    await page.waitForFunction(() => document.querySelector(".read-item.selected").dataset.itemId !== "s2-0");
    assert.match(await page.locator(".read-item.selected").getAttribute("data-item-id"), /^s2-/);
  } finally {
    await page.close();
  }
});

test("scrolling down after clicking a visible reading never selects an earlier item", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 720 } });
  try {
    const data = navigationPaper();
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    const reader = page.locator("#paper");
    await reader.locator("[data-item-id='s1-1']").click();
    const top = await reader.evaluate((node) => node.scrollTop);
    await page.mouse.wheel(0, 12);
    await page.waitForFunction((prev) => document.querySelector("#paper").scrollTop > prev, top);
    await waitForScrollFrames(page);
    assert.equal(await reader.locator(".selected").getAttribute("data-item-id"), "s1-1");
    await page.mouse.wheel(0, 650);
    await page.waitForFunction(() => document.querySelector(".read-item.selected").dataset.itemId !== "s1-1");
    assert.match(await reader.locator(".selected").getAttribute("data-item-id"), /^s1-[2-9]$/);
  } finally {
    await page.close();
  }
});

test("opening a reordered paper shows the first selected item's PDF page", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 720 } });
  try {
    const data = navigationPaper();
    data.sections.reverse();
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    await page.locator(".read-item.selected").waitFor();
    await waitForScrollFrames(page);
    assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "s2-0");
    assert.equal(await page.locator("#page-number").inputValue(), "2");
    const visible = await page.locator(".page-box.selected").evaluate((node) => {
      const bounds = node.getBoundingClientRect(), pane = node.closest("#pages").getBoundingClientRect();
      return bounds.top >= pane.top && bounds.bottom <= pane.bottom;
    });
    assert.equal(visible, true);
  } finally {
    await page.close();
  }
});

test("zoom keeps a selected right-column source region in view", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 720 } });
  try {
    const data = navigationPaper();
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    await page.getByRole("navigation", { name: "Sections" }).getByRole("button", { name: /Discussion/ }).click();
    for (let n = 0; n < 5; n++) await page.getByRole("button", { name: "Zoom in", exact: true }).click();
    await waitForScrollFrames(page);
    const centered = await page.locator("#pages").evaluate((pane) => {
      const bounds = pane.querySelector(".selected").getBoundingClientRect(), rect = pane.getBoundingClientRect();
      return Math.abs((bounds.left + bounds.right) / 2 - rect.left - pane.clientWidth / 2) < 2 &&
        Math.abs((bounds.top + bounds.bottom) / 2 - rect.top - pane.clientHeight / 2) < 2;
    });
    assert.equal(centered, true);
  } finally {
    await page.close();
  }
});

test("a save from a dock retains a newer selection made while the response was pending", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 720 } });
  try {
    const data = navigationPaper();
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    let release;
    const saved = new Promise((resolve) => { release = resolve; });
    await page.route("**/api/action", async (route) => {
      await saved;
      data.sections[0].items[0].text = "Edited.";
      data.revision++;
      await route.fulfill({ json: data });
    });
    await page.goto(url);
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await page.getByRole("textbox").fill("Edited.");
    const request = page.waitForRequest("**/api/action");
    await page.getByRole("button", { name: "Save reading" }).click();
    await request;
    await page.getByRole("navigation", { name: "Sections" }).getByRole("button", { name: /Discussion/ }).click();
    release();
    await page.locator("#paper").getByText("Edited.", { exact: true }).waitFor();
    await waitForScrollFrames(page);
    assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "s2-0");
    assert.equal(await page.locator("#page-number").inputValue(), "2");
  } finally {
    await page.close();
  }
});

test("saving an edit preserves a PDF page opened independently from the dock", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 720 } });
  try {
    const data = navigationPaper();
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.route("**/api/action", (route) => {
      data.sections[0].items[0].text = "Saved.";
      data.revision++;
      return route.fulfill({ json: data });
    });
    await page.goto(url);
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await page.getByRole("textbox").fill("Saved.");
    await page.getByRole("button", { name: "Next PDF page" }).click();
    await page.getByRole("button", { name: "Save reading" }).click();
    await page.locator("#paper").getByText("Saved.", { exact: true }).waitFor();
    await waitForScrollFrames(page);
    assert.equal(await page.locator("#page-number").inputValue(), "2");
    assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "s1-0");
  } finally {
    await page.close();
  }
});

test("untrusted readings cannot execute scripts or fetch external resources", async () => {
  const data = structuredClone(paper);
  const attack = "window.__readerXss += 1";
  data.sections[0].items[0].text = [
    "**Source survived**",
    `<img src='/asset/fig.png' onload='${attack}' onerror='${attack}'>`,
    `<svg onload='${attack}'><foreignObject><iframe src='https://example.invalid/forbidden'></iframe></foreignObject></svg>`,
    `<script>${attack}</script>`,
    `<a href='javascript:${attack}'>unsafe link</a>`,
    `<object data='https://example.invalid/forbidden'></object>`,
    `<img src='https://example.invalid/forbidden' srcset='https://example.invalid/another 2x'>`,
    `<math><mtext><img src=x onerror='${attack}'></mtext></math>`,
  ].join("\n\n");
  const page = await browser.newPage();
  const external = [];
  page.on("request", (req) => { if (!req.url().startsWith(url)) external.push(req.url()); });
  try {
    await page.addInitScript(() => { window.__readerXss = 0; });
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    const reading = page.locator("[data-item-id='intro'] .markdown");
    await reading.getByText("Source survived", { exact: true }).waitFor();
    await page.waitForLoadState("networkidle");
    assert.equal(await page.evaluate(() => window.__readerXss), 0);
    assert.equal(await reading.locator("script,svg,iframe,object,[onload],[onerror],[href],[srcset]").count(), 0);
    assert.deepEqual(external, []);
  } finally {
    await page.close();
  }
});

test("renders the entire paper with local math, tables and figures, and keeps the original Markdown", async () => {
  const page = await browser.newPage({ viewport: { width: 1500, height: 960 } });
  const external = [];
  page.on("request", (req) => {
    if (!req.url().startsWith(url)) external.push(req.url());
  });
  try {
    await page.goto(url);
    assert.equal(await page.locator("[data-item-id]").count(), 5);
    assert.equal(await page.locator("[data-item-id='intro'] strong").textContent(), "important");
    assert.equal(await page.locator("[data-item-id='intro'] .katex").count(), 1);
    assert.equal(await page.locator("[data-item-id='eq'] .katex-display").count(), 1);
    assert.equal(await page.locator("[data-item-id='tab'] td").first().getAttribute("rowspan"), "2");
    assert.equal(await page.locator("[data-item-id='fig'] img").getAttribute("src"), "/asset/fig.png");
    assert.equal(await page.locator("[data-item-id='extra'] [href]").count(), 0);
    assert.deepEqual(external, []);
    await page.getByRole("button", { name: "Raw", exact: true }).click();
    assert.equal(
      await page.locator("[data-item-id='fig'] pre").innerText(),
      "![Spectrum](assets/spectrum.png)",
    );
  } finally {
    await page.close();
  }
});

test("lists the exact outstanding items by section and takes the reviewer to their position", async () => {
  const data = structuredClone(paper);
  const [owner, other] = data.sections;
  Object.assign(owner.items[1], { needs_decision: true, reason: "Wrong sign" });
  Object.assign(owner.items[2], { optional: true, resolved: true });
  Object.assign(owner.items[3], { optional: true, included: false });
  Object.assign(other.items[0], { optional: true, source_gap: true, needs_decision: true, text: "" });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const posts = [];
  try {
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.route("**/api/action", (route) => {
      const payload = route.request().postDataJSON();
      posts.push(payload);
      assert.equal(payload.action, "omit");
      Object.assign(owner.items[3], { resolved: true });
      data.revision++;
      return route.fulfill({ json: data });
    });
    await page.goto(url);
    const list = page.locator("#dialog .issue-list");
    await page.getByRole("button", { name: "Approve section", exact: true }).click();
    assert.equal(await list.getByRole("button").count(), 2);
    assert.match(await list.getByRole("button").first().innerText(), /Item 2.*Flagged/s);
    assert.match(await list.getByRole("button").last().innerText(), /Item 4.*Alternative.only/s);
    await list.getByRole("button").last().click();
    assert.equal(await page.locator("#paper [aria-current=true]").getAttribute("data-item-id"), "fig");
    assert.equal(posts.length, 0);
    await page.getByRole("button", { name: "Compare readings" }).click();
    await page.getByRole("button", { name: "Omit from export", exact: true }).click();
    const count = page.locator("#section-issues");
    await page.waitForFunction(() => document.getElementById("section-issues").textContent.includes("1 to review"));
    assert.match(await count.innerText(), /1 to review/);
    assert.equal(posts.length, 1);
    await page.getByRole("button", { name: "1 item to review in Discussion" }).click();
    assert.match(await list.innerText(), /Unmatched source region/);
    await list.getByRole("button").click();
    assert.equal(await page.locator("#paper [aria-current=true]").getAttribute("data-item-id"), "extra");
  } finally {
    await page.close();
  }
});

test("hiding sections expands comparison on desktop and retains a working drawer on narrow screens", async () => {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  try {
    await page.goto(url);
    const close = page.getByRole("button", { name: "Hide sections" });
    const open = page.getByRole("button", { name: "Show sections" });
    assert.equal(await close.isVisible(), true);
    const source = page.locator(".source");
    const width = (await source.boundingBox()).width;
    await page.getByRole("button", { name: "Compare readings" }).click();
    await close.click();
    assert.equal(await page.locator("#outline").isVisible(), false);
    assert.equal(await open.getAttribute("aria-expanded"), "false");
    assert.ok((await source.boundingBox()).width > width + 60);
    assert.ok((await page.locator("#dialog").boundingBox()).width > width);
    await page.reload();
    assert.equal(await open.isVisible(), true);
    await open.click();
    assert.equal(await close.isVisible(), true);
    await page.setViewportSize({ width: 900, height: 800 });
    await open.click();
    assert.equal(await open.getAttribute("aria-expanded"), "true");
    await page.locator(".outline-row").last().click();
    assert.equal(await page.locator("#outline").isVisible(), false);
    assert.equal(await open.getAttribute("aria-expanded"), "false");
    await page.setViewportSize({ width: 1440, height: 900 });
    assert.equal(await close.isVisible(), true);
  } finally {
    await page.close();
  }
});

test("choosing an alternative explicitly submits the selected engine and revision", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  let acknowledge;
  const acknowledgement = new Promise((resolve) => { acknowledge = resolve; });
  try {
    await page.goto(url);
    await page.locator("[data-item-id='eq']").click({ timeout: 3000 });
    assert.equal(await page.locator("[data-item-id='eq']").getAttribute("aria-current"), "true");
    await page.getByRole("button", { name: "Compare readings" }).click();
    const response = structuredClone(paper);
    response.revision += 1;
    response.sections[0].items[1].engine = "marker";
    response.sections[0].items[1].text = "$$E=mc^2$$";
    await page.route("**/api/action", async (route) => {
      await acknowledgement;
      await route.fulfill({ json: response });
    });
    const requested = page.waitForRequest("**/api/action");
    await page.getByRole("button", { name: "Use marker reading" }).click();
    assert.deepEqual((await requested).postDataJSON(), {
      action: "select",
      revision: 1,
      section: "s1",
      item: "eq",
      engine: "marker",
    });
    assert.equal(await page.locator("dialog[open]").count(), 1);
    acknowledge();
    await page.locator("dialog[open]").waitFor({ state: "hidden" });
    assert.equal(await page.locator("[data-item-id='eq'] .katex annotation").textContent(), "E=mc^2");
    assert.equal(await page.locator("dialog[open]").count(), 0);
  } finally {
    acknowledge();
    await page.close();
  }
});

test("item and section flags explicitly request forced OCR only when checked", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  try {
    for (const wholeSection of [false, true]) {
      await page.goto(url);
      await page.locator("[data-item-id='eq']").click();
      if (wholeSection) {
        await page.getByRole("button", { name: "Section actions" }).click();
        await page.getByRole("button", { name: "Flag section & retry" }).click();
      } else {
        await page.locator("#retry").click();
      }
      const checkbox = page.getByRole("checkbox", { name: "Force OCR from the page image" });
      assert.ok((await checkbox.boundingBox()).width <= 28);
      await checkbox.check();
      await page.route("**/api/action", (route) => route.fulfill({ json: structuredClone(paper) }));
      const requested = page.waitForRequest("**/api/action");
      await page.getByRole("dialog").getByRole("button", { name: "Flag & retry", exact: true }).click();
      const payload = (await requested).postDataJSON();
      assert.equal(payload.force_ocr, true);
      assert.equal(payload.section, "s1");
      assert.equal(payload.item, wholeSection ? undefined : "eq");
      if (!wholeSection) await page.getByRole("button", { name: "Close dialog" }).click();
    }
    await page.goto(url);
    await page.locator("#retry").click();
    const requested = page.waitForRequest("**/api/action");
    await page.getByRole("dialog").getByRole("button", { name: "Flag & retry", exact: true }).click();
    assert.equal((await requested).postDataJSON().force_ocr, undefined);
  } finally {
    await page.close();
  }
});

test("forced OCR candidates show readable provenance and do not duplicate the selected variant", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  try {
    const data = structuredClone(paper);
    const equation = data.sections[0].items[1];
    const original = equation.text;
    equation.text = "$$E=mc^2$$";
    equation.reading_key = "mineru:ocr:1";
    equation.alternatives = { mineru: original, "mineru:ocr:1": equation.text };
    equation.candidate_metadata = {
      "mineru:ocr:1": { engine: "mineru", force_ocr: true, label: "MinerU · forced OCR", cache_key: "private-cache-hash" },
    };
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    await page.locator("[data-item-id='eq']").click();
    await page.getByRole("button", { name: "Compare readings" }).click();
    const dialog = page.getByRole("dialog");
    assert.equal(await dialog.locator(".candidate").count(), 2);
    assert.equal(await dialog.getByRole("heading", { name: "MinerU · forced OCR · Current reading", exact: true }).count(), 1);
    const text = await dialog.innerText();
    assert.ok(!text.includes("mineru:ocr:1"));
    assert.ok(!text.includes("private-cache-hash"));
    await page.getByRole("button", { name: "Close dialog" }).click();
    equation.text = original;
    delete equation.reading_key;
    await page.goto(url);
    await page.locator("[data-item-id='eq']").click();
    await page.getByRole("button", { name: "Compare readings" }).click();
    await page.route("**/api/action", (route) => route.fulfill({ json: data }));
    const requested = page.waitForRequest("**/api/action");
    await page.getByRole("button", { name: "Use MinerU · forced OCR reading", exact: true }).click();
    assert.equal((await requested).postDataJSON().engine, "mineru:ocr:1");
  } finally {
    await page.close();
  }
});

test("an older merged reviewer reading cannot inherit a stale OCR variant label", async () => {
  const page = await browser.newPage();
  try {
    const data = structuredClone(paper);
    const equation = data.sections[0].items[1];
    equation.engine = "reviewer";
    equation.text = "A joined reviewer passage.";
    equation.reading_key = "mineru:ocr:1";
    equation.alternatives = { reviewer: equation.text };
    equation.candidate_metadata = {
      "mineru:ocr:1": { engine: "mineru", force_ocr: true, label: "MinerU · forced OCR" },
    };
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    await page.locator("[data-item-id='eq']").click();
    await page.getByRole("button", { name: "Compare readings" }).click();
    const dialog = page.getByRole("dialog");
    assert.equal(await dialog.locator(".candidate").count(), 1);
    assert.equal(await dialog.getByRole("heading", { name: "Reviewer · Current reading", exact: true }).count(), 1);
    assert.ok(!(await dialog.innerText()).includes("MinerU · forced OCR"));
  } finally {
    await page.close();
  }
});

test("adding an omitted region by keyboard uses the original page coordinates and permits a retry", async () => {
  const page = await browser.newPage({ viewport: { width: 1200, height: 800 } });
  try {
    await page.goto(url);
    await page.getByRole("button", { name: "Mark a missing region" }).click();
    await page.getByRole("button", { name: "Enter coordinates" }).click({ timeout: 2000 });
    for (const [name, value] of [
      ["Page", "2"],
      ["Left", "90"],
      ["Top", "105"],
      ["Right", "700"],
      ["Bottom", "820"],
    ]) {
      await page.getByRole("dialog").getByLabel(name, { exact: true }).fill(value);
    }
    await page.getByRole("button", { name: "Preview region" }).click();
    await page.getByLabel("Missing material").selectOption("table");
    const data = structuredClone(paper);
    data.revision = 2;
    const added = {
      id: "omission",
      kind: "table",
      text: "",
      engine: "reviewer",
      locations: [{ page: 2, bbox: [90, 105, 700, 820] }],
      needs_decision: true,
    };
    data.sections[0].items.splice(1, 0, added);
    const sent = [];
    await page.route("**/api/action", async (route) => {
      sent.push(route.request().postDataJSON());
      if (sent.length === 2) {
        data.revision = 3;
        added.alternatives = { docling: "| Voltage |\n| --- |\n| 3 |" };
        added.retry_status = "Docling candidate ready.";
      }
      await route.fulfill({ json: data });
    });
    await page.getByRole("button", { name: "Add & retry" }).click();
    await page.getByRole("button", { name: "Use docling reading" }).waitFor({ timeout: 3000 });
    assert.deepEqual(sent[0], {
      revision: 1,
      action: "region",
      section: "s1",
      item: "intro",
      page: 2,
      bbox: [90, 105, 700, 820],
      kind: "table",
    });
    assert.deepEqual(sent[1], {
      revision: 2,
      action: "retry",
      section: "s1",
      item: "omission",
      reason: "Missing from extraction",
    });
  } finally {
    await page.close();
  }
});

test("comparison leaves the source zoom accessible and switches to a new item safely", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  try {
    await page.goto(url);
    await page.locator("[data-item-id='eq']").click();
    await page.getByRole("button", { name: "Compare readings" }).click();
    await page.getByRole("button", { name: "Zoom in", exact: true }).click({ timeout: 1600 });
    assert.equal(await page.getByRole("button", { name: "125%" }).count(), 1);
    await page.keyboard.press("Escape");
    await page.keyboard.press("j");
    assert.equal(await page.locator("[data-item-id='tab']").getAttribute("aria-current"), "true");
  } finally {
    await page.close();
  }
});

test("a numeric warning requires actual differing values and includes both readings in context", async () => {
  const page = await browser.newPage();
  try {
    const data = structuredClone(paper);
    data.sections[0].items[0].numbers_differ = [];
    const item = data.sections[0].items[2];
    item.text = "Mean gap 6.3 eV at room temperature.";
    item.numbers_differ = ["6.3", "6.8"];
    item.needs_decision = true;
    item.number_choice_required = true;
    item.alternatives = { quick: "Mean gap 6.8 eV at room temperature." };
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    assert.equal(await page.locator("[data-item-id='intro']").getByText("Numbers differ").count(), 0);
    await page.getByRole("button", { name: "Approve section" }).click();
    await page.getByRole("button", { name: /Check disputed number/ }).click({ timeout: 2000 });
    assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "tab");
    await page.getByRole("button", { name: "Compare readings" }).click();
    const panel = page.getByRole("dialog");
    assert.equal(await panel.getByRole("button", { name: /Keep .+ reading/ }).count(), 1);
    assert.equal(await panel.getByRole("button", { name: /Use quick reading/ }).count(), 1);
    assert.equal(await panel.getByRole("button", { name: "Edit reading" }).count(), 1);
    assert.match(await panel.innerText(), /Differing values[^\n]*6\.3[^\n]*6\.8/);
    assert.equal(
      await panel.getByText("Mean gap 6.3 eV at room temperature.", { exact: true }).first().isVisible(),
      true,
    );
    assert.equal(
      await panel.getByText("Mean gap 6.8 eV at room temperature.", { exact: true }).first().isVisible(),
      true,
    );
  } finally {
    await page.close();
  }
});

test("keeps the approved figure description below its original caption and distinguishes missing source regions", async () => {
  const page = await browser.newPage();
  try {
    const data = structuredClone(paper);
    const group = data.sections[0];
    group.items[3].kind = "image";
    group.items[3].description = "The two peaks are resolved.";
    group.items.push({
      id: "caption",
      kind: "para",
      text: "Figure 1. The spectrum.",
      engine: "mineru",
      locations: place,
    });
    group.items.push({
      id: "gap",
      kind: "para",
      text: "",
      engine: "mineru",
      locations: place,
      optional: true,
      source_gap: true,
      needs_decision: true,
      reason: "Unmatched block.",
    });
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    await page.locator("[data-item-id='gap']").waitFor();
    const paperText = await page.locator("#paper").innerText();
    assert.ok(
      paperText.indexOf("Figure 1. The spectrum.") < paperText.indexOf("The two peaks are resolved."),
    );
    const gap = await page.locator("[data-item-id='gap']").innerText();
    assert.match(gap, /Unmatched source region/);
    assert.doesNotMatch(gap, /Alternative-only/);
  } finally {
    await page.close();
  }
});

test("reports export failures in the reader and downloads a successful reviewed package", async () => {
  const page = await browser.newPage();
  try {
    const data = structuredClone(paper);
    data.sections.forEach((s) => {
      s.status = "approved";
    });
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.route("**/export/reviewed.md", (route) =>
      route.fulfill({ status: 400, json: { error: "Reviewed Markdown still has a missing figure." } }),
    );
    await page.route("**/export/reviewed.zip", (route) =>
      route.fulfill({ body: Buffer.from("PK"), contentType: "application/zip" }),
    );
    await page.goto(url);
    await page.getByRole("button", { name: "Export", exact: true }).click();
    await page.getByRole("link", { name: "Download reviewed Markdown", exact: true }).click();
    await page.getByRole("alert").waitFor({ timeout: 1600 });
    assert.match(await page.getByRole("alert").innerText(), /missing figure/);
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: "Download reviewed Markdown with figures (.zip)" }).click();
    assert.equal((await download).suggestedFilename(), "reviewed.zip");
  } finally {
    await page.close();
  }
});

test("distinguishes a flagged formula from a completed pass and shows each check's evidence", async () => {
  const page = await browser.newPage();
  try {
    const data = structuredClone(paper);
    const group = data.sections[0];
    const equation = group.items[1];
    equation.validation = { status: "completed", flag: true, similarity: 0.437, compiles: true };
    group.items.push(
      { ...equation, id: "stale", validation: { status: "stale", error: "Source region changed." } },
      { ...equation, id: "pass", validation: { status: "completed", flag: false, similarity: 0.93 } },
      {
        ...equation,
        id: "failed",
        validation: { status: "failed", flag: true, error: "Formula failed to compile." },
      },
      {
        ...equation,
        id: "unavailable",
        validation: { status: "unavailable", error: "Source crop unavailable." },
      },
    );
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    const flagged = page.locator("[data-item-id='eq']");
    await flagged.waitFor();
    assert.equal(await flagged.getByText("Automated check flagged", { exact: true }).count(), 1);
    const pass = page.locator("[data-item-id='pass']");
    assert.equal(await pass.getByText("Automated check completed", { exact: true }).count(), 1);
    const colorOf = (label) => label.evaluate((node) => getComputedStyle(node).color);
    assert.notEqual(
      await colorOf(flagged.getByText("Automated check flagged")),
      await colorOf(pass.getByText("Automated check completed")),
    );
    for (const [id, status, reason] of [
      ["stale", "Automated check out of date", "Source region changed."],
      ["eq", "Automated check flagged", "Source-image similarity 0.437"],
      ["failed", "Automated check failed", "Formula failed to compile."],
      ["unavailable", "Automated check unavailable", "Source crop unavailable."],
    ]) {
      await page.locator("[data-item-id='" + id + "']").click();
      await page.getByRole("button", { name: "Compare readings" }).click();
      const detail = await page.getByRole("dialog").innerText();
      assert.ok(detail.includes(status) && detail.includes(reason), detail);
      if (id === "eq") assert.match(detail, /compare.*source/i);
      await page.getByRole("button", { name: "Close dialog" }).click();
    }
  } finally {
    await page.close();
  }
});

test("retry history retains the engine version and original source region after the item moves", async () => {
  const page = await browser.newPage();
  try {
    const data = structuredClone(paper);
    const item = data.sections[0].items[1];
    item.history = [
      {
        action: "retry result",
        at: "2026-12-01",
        engine: "marker",
        reason: "Check signs",
        extraction: { package_version: "2.7.3", locations: [{ page: 2, bbox: [50, 40, 700, 300] }] },
      },
      { action: "retry result", engine: "marker", run_id: "bundled-17", recorded_run_id: "external-23" },
    ];
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    await page.locator("[data-item-id='eq']").click();
    await page.getByRole("button", { name: "More item actions" }).click();
    await page.getByRole("button", { name: "Decision history" }).click();
    const history = await page.getByRole("dialog").innerText();
    assert.match(history, /Marker 2\.7\.3/);
    assert.match(history, /Extraction run · bundled-17/);
    assert.match(history, /Originally recorded as external-23/);
    assert.match(history, /Page 2.*50, 40, 700, 300/);
  } finally {
    await page.close();
  }
});

test("keeps tiny PDF targets visible and clickable at the page edges across zoom levels", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 830 } });
  try {
    const data = structuredClone(paper);
    data.sections[0].items[1].locations = [{ page: 2, bbox: [999, 999, 1000, 1000] }];
    data.sections[0].items[2].locations = [{ page: 1, bbox: [0, 0, 1, 1] }];
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    await page.locator("[data-item-id='intro']").waitFor();
    for (const zoomClicks of [0, 8]) {
      for (let i = 0; i < zoomClicks; i++) await page.getByRole("button", { name: "Zoom in" }).click();
      for (const [id, name] of [
        ["eq", "Equation on page 2"],
        ["tab", "Table on page 1"],
      ]) {
        const box = page.getByRole("button", { name, exact: true });
        await box.click();
        assert.equal(await page.locator("[data-item-id='" + id + "']").getAttribute("aria-current"), "true");
        const geometry = await box.evaluate((node) => {
          const rect = node.getBoundingClientRect(),
            page = node.parentElement.getBoundingClientRect();
          return {
            width: rect.width,
            height: rect.height,
            stroke: parseFloat(getComputedStyle(node).borderTopWidth),
            inside:
              rect.left >= page.left && rect.right <= page.right &&
              rect.top >= page.top && rect.bottom <= page.bottom,
          };
        });
        assert.ok(geometry.inside && geometry.width >= 12 && geometry.height >= 12, JSON.stringify(geometry));
        assert.ok(geometry.stroke >= 2, JSON.stringify(geometry));
      }
    }
  } finally {
    await page.close();
  }
});

test("shows an unlocated reading in page context and lets the reviewer place it or visit the preceding item", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 830 } });
  try {
    const data = structuredClone(paper);
    data.sections[0].items[1].locations = [
      { page: 2, bbox: [650, 670, 750, 715], method: "pdf_text_context" },
    ];
    Object.assign(data.sections[0].items[2], { kind: "para", text: "X", locations: [], anchor_page: 2 });
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    const source = page.getByRole("region", { name: "Source PDF", exact: true });
    for (let i = 0; i < 4; i++) await page.getByRole("button", { name: "Zoom in" }).click();
    await page.locator("[data-item-id='tab']").click();
    assert.match(await source.innerText(), /exact source location unknown/i);
    assert.equal(await source.locator(".page-box.selected").count(), 0);
    const previous = source.getByRole("button", { name: "Equation on page 2", exact: true });
    const contextVisible = await previous.evaluate((box) => {
      const viewport = box.closest("#pages").getBoundingClientRect(),
        bounds = box.getBoundingClientRect();
      return (
        bounds.top >= viewport.top && bounds.bottom <= viewport.bottom &&
        bounds.left >= viewport.left && bounds.right <= viewport.right
      );
    });
    assert.ok(contextVisible);
    await source.getByRole("button", { name: "Place item", exact: true }).click();
    assert.match(await source.innerText(), /drag across this item/i);
    await source.getByRole("button", { name: "Cancel", exact: true }).click();
    await source.getByRole("button", { name: /go to preceding reading/i }).click();
    assert.equal(await page.locator("[data-item-id='eq']").getAttribute("aria-current"), "true");
    assert.equal(await source.locator(".page-box.selected").count(), 1);
    assert.match(await source.innerText(), /matched in PDF text layer/i);
    assert.equal(await source.getByRole("button", { name: "Place item", exact: true }).count(), 0);
  } finally {
    await page.close();
  }
});

test("clicking a glyph inside a selected PDF paragraph selects the glyph reading", async () => {
  const page = await browser.newPage();
  try {
    const data = structuredClone(paper);
    data.sections[0].items[1].locations = [{ page: 1, bbox: [300, 150, 307, 165] }];
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    const glyph = page.getByRole("button", { name: "Equation on page 1", exact: true });
    await glyph.waitFor();
    assert.equal(await page.locator("[data-item-id='intro']").getAttribute("aria-current"), "true");
    const rect = await glyph.boundingBox();
    await page.mouse.click(rect.x + rect.width / 2, rect.y + rect.height / 2);
    assert.equal(await page.locator("[data-item-id='eq']").getAttribute("aria-current"), "true");
  } finally {
    await page.close();
  }
});

test("centers a page-two equation at high zoom and follows reading scroll only while linked", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 830 } });
  try {
    const data = structuredClone(paper);
    data.sections = [1, 2].map((num) => ({
      id: "s" + num,
      title: "Section " + num,
      status: "pending",
      items: Array.from({ length: 18 }, (_, n) => ({
        id: "p" + num + "i" + n,
        kind: n === 0 && num === 2 ? "display" : "para",
        text: n === 0 && num === 2 ? "$$E=mc^2$$" : ("Page " + num + ", paragraph " + n + ". ").repeat(12),
        locations: [
          {
            page: num,
            bbox: n === 0 && num === 2 ? [640, 50, 760, 78] : [80, 80 + 40 * n, 460, 105 + 40 * n],
          },
        ],
        engine: "mineru",
      })),
    }));
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    await page.locator("[data-item-id='p1i0']").waitFor();
    for (let n = 0; n < 4; n++) await page.getByRole("button", { name: "Zoom in", exact: true }).click();
    await page
      .getByRole("navigation", { name: "Sections" })
      .getByRole("button", { name: /Section 2/ })
      .click();
    // Let queued PDF and Markdown scroll events settle before inspecting the actual viewports.
    const frames = () =>
      page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
    await frames();
    const source = page.locator("#pages");
    const offsets = await source.evaluate((pane) => {
      const rect = pane.getBoundingClientRect(),
        box = pane.querySelector(".page-box.selected").getBoundingClientRect();
      return {
        x: Math.abs((box.left + box.right) / 2 - rect.left - pane.clientWidth / 2),
        y: Math.abs((box.top + box.bottom) / 2 - rect.top - pane.clientHeight / 2),
      };
    });
    assert.ok(offsets.y < 4 && offsets.x < 4, JSON.stringify(offsets));
    assert.equal(await page.getByRole("spinbutton", { name: "PDF page number" }).inputValue(), "2");
    assert.equal(await page.locator("[data-item-id='p2i0']").getAttribute("aria-current"), "true");
    await page.keyboard.press("j");
    await frames();
    assert.equal(await page.locator("[data-item-id='p2i1']").getAttribute("aria-current"), "true");
    const scrollReading = async (end) => {
      await page
        .locator("#paper")
        .evaluate((node, last) => (node.scrollTop = last ? node.scrollHeight : 0), end);
      await frames();
    };
    await scrollReading(false);
    assert.equal(await page.getByRole("spinbutton", { name: "PDF page number" }).inputValue(), "1");
    const toggle = page.getByRole("button", { name: "Link reading scroll to PDF" });
    assert.equal(await toggle.getAttribute("aria-pressed"), "true");
    await toggle.click();
    await scrollReading(true);
    assert.equal(await page.getByRole("spinbutton", { name: "PDF page number" }).inputValue(), "1");
    await toggle.click();
    await frames();
    assert.equal(await page.getByRole("spinbutton", { name: "PDF page number" }).inputValue(), "2");
    const readingTop = await page.locator("#paper").evaluate((n) => n.scrollTop);
    const equationPageTop = await source.evaluate((n) => n.scrollTop);
    await source.evaluate((n) => (n.scrollTop = 0));
    await frames();
    assert.equal(await page.getByRole("spinbutton", { name: "PDF page number" }).inputValue(), "1");
    assert.equal(await page.locator("#paper").evaluate((n) => n.scrollTop), readingTop);
    await source.evaluate((n, top) => (n.scrollTop = top), equationPageTop);
    await frames();
    assert.equal(await page.getByRole("spinbutton", { name: "PDF page number" }).inputValue(), "2");
  } finally {
    await page.close();
  }
});

test("Enter on a figure edits its Markdown and existing description together beside its caption", async () => {
  const page = await browser.newPage();
  try {
    const data = structuredClone(paper);
    const figure = data.sections[0].items[3];
    const filename = "a".repeat(64) + ".png";
    figure.text = `![Spectrum](assets/${filename})`;
    figure.preview = `![Spectrum](/asset/${filename})`;
    figure.description = "Original annotation.";
    data.sections[0].items.push({ id: "caption", kind: "para", text: "Figure 1. Spectrum.", locations: place });
    await page.route("**/api/review", route => route.fulfill({json: data}));
    let payload;
    await page.route("**/api/action", async route => {
      payload = route.request().postDataJSON();
      Object.assign(figure, {text: payload.text, description: payload.description});
      data.revision++;
      await route.fulfill({json: data});
    });
    await page.goto(url);
    const row = page.locator('article[data-item-id="fig"]');
    await row.click();
    await row.press("Enter");
    const dialog = page.getByRole("dialog");
    const description = dialog.getByRole("textbox", {name: "Reviewer description"});
    assert.equal(await description.count(), 1);
    assert.equal(await description.inputValue(), figure.description);
    assert.ok(await dialog.getByText("Figure 1. Spectrum.", {exact:true}).isVisible());
    assert.ok(await dialog.getByRole("img", {name:"Spectrum"}).count() >= 1);
    const markdown = dialog.getByRole("textbox", {name: "Candidate Markdown"});
    await markdown.fill(`![Peak](assets/${filename})`);
    assert.equal(await dialog.getByRole("img", {name: "Peak"}).count(), 1);
    await description.fill("A narrow peak.");
    await dialog.getByRole("button", {name: "Save reading"}).click();
    await dialog.waitFor({state: "hidden"});
    assert.equal(payload.action, "edit");
    assert.equal(payload.description, "A narrow peak.");
    assert.equal(payload.text, `![Peak](assets/${filename})`);
    await page.locator('article[data-item-id="intro"]').click();
    await page.locator("#edit").click();
    assert.equal(await dialog.getByRole("textbox", {name: "Reviewer description"}).count(), 0);
  } finally { await page.close(); }
});

test("Export locates a remote figure and records an explicit description or local file", async () => {
  const page = await browser.newPage();
  try {
    const data = structuredClone(paper);
    const fig = data.sections[0].items[3];
    const remote = "https://example.invalid/spectrum.png";
    fig.text = fig.preview = "![Spectrum](" + remote + ")";
    fig.description = "The spectrum has two peaks.";
    fig.figure_issues = [{ field: "text", offset: 0, label: "Spectrum", url: remote }];
    data.sections.forEach((s) => s.status = "approved");
    await page.route("**/api/review", (route) => route.fulfill({ json: data }));
    await page.route("**/api/action", (route) => route.fulfill({ json: data }));
    await page.route("**/api/figure?**", (route) => route.fulfill({ json: data }));
    await page.goto(url);
    for (const choice of ["description", "file"]) {
      await page.getByRole("button", { name: "Export", exact: true }).click();
      assert.equal(await page.getByRole("link", { name: /Download reviewed/ }).count(), 0);
      await page.getByRole("button", { name: /Resolve.*Spectrum/ }).click({ timeout: 1800 });
      assert.equal(await page.locator(".read-item.selected").getAttribute("data-item-id"), "fig");
      if (choice === "description") {
        assert.equal(await page.getByLabel("Replacement description").inputValue(), fig.description);
        const request = page.waitForRequest("**/api/action");
        await page.getByRole("button", { name: "Use description instead of image" }).click();
        const payload = (await request).postDataJSON();
        assert.equal(payload.item, "fig");
        assert.equal(payload.choice, "description");
        assert.equal(payload.description, fig.description);
      } else {
        await page.getByLabel("Local image file").setInputFiles({ name: "plot.png", mimeType: "image/png", buffer: pixel });
        const request = page.waitForRequest("**/api/figure?**", { timeout: 4000 });
        await page.getByRole("button", { name: "Use local image" }).click();
        const upload = await request;
        assert.equal(new URL(upload.url()).searchParams.get("item"), "fig");
        assert.deepEqual(upload.postDataBuffer(), pixel);
      }
      await page.locator("dialog").waitFor({ state: "hidden" });
    }
  } finally {
    await page.close();
  }
});
