// SPDX-License-Identifier: Apache-2.0
// Rebuild the offline browser distribution with npm ci && npm run vendor.
import { copyFile, mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

process.chdir(fileURLToPath(new URL(".", import.meta.url)));
const destination = "vendor";
await mkdir(destination + "/fonts", { recursive: true });
const packages = {
  "markdown-it": ["dist/browser/markdown-it.umd.min.js", "markdown-it.min.js"],
  "markdown-it-texmath": ["texmath.js", "texmath.js"],
  dompurify: ["dist/purify.min.js", "purify.min.js"],
  katex: ["dist/katex.min.js", "katex.min.js"],
};
for (const [name, [from, to]] of Object.entries(packages)) {
  await copyFile("node_modules/" + name + "/" + from, destination + "/" + to);
}
await copyFile("node_modules/katex/dist/contrib/auto-render.min.js", destination + "/auto-render.min.js");
const css = await readFile("node_modules/katex/dist/katex.min.css", "utf8");
// All supported browsers use WOFF2. Keep the offline bundle free of duplicate font formats.
await writeFile(
  destination + "/katex.min.css",
  css.replace(/,url\([^)]*\.(?:woff|ttf)\) format\([^)]*\)/g, ""),
);
for (const file of await readdir("node_modules/katex/dist/fonts")) {
  if (file.endsWith(".woff2"))
    await copyFile("node_modules/katex/dist/fonts/" + file, destination + "/fonts/" + file);
}
for (const [name, style] of [
  ["source-sans-3", "normal"],
  ["stix-two-text", "normal"],
  ["stix-two-text", "italic"],
]) {
  const file = name + "-latin-wght-" + style + ".woff2";
  await copyFile(
    "node_modules/@fontsource-variable/" + name + "/files/" + file,
    destination + "/fonts/" + file,
  );
}
const notices = [];
const licensed = {
  ...packages,
  entities: null,
  "linkify-it": null,
  mdurl: null,
  "punycode.js": null,
  "uc.micro": null,
  "@fontsource-variable/source-sans-3": null,
  "@fontsource-variable/stix-two-text": null,
};
for (const name of Object.keys(licensed)) {
  const dir = "node_modules/" + name;
  const manifest = JSON.parse(await readFile(dir + "/package.json", "utf8"));
  for (const file of (await readdir(dir)).filter((name) => /^license($|[-.])/i.test(name))) {
    notices.push(
      name +
        " " +
        manifest.version +
        " — " +
        file +
        "\n\n" +
        (await readFile(dir + "/" + file, "utf8")).trim(),
    );
  }
}
await writeFile(destination + "/LICENSES.txt", notices.join("\n\n====================\n\n") + "\n");
