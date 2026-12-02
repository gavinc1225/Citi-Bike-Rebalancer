// Builds docs/a3/CSCI4150_A3_Citi_Bike_Rebalancer.pdf from the markdown files in docs/a3/.
//   node build_report.js
// Needs puppeteer-core and marked installed (set A3_TOOLS to the folder holding node_modules), plus Chrome.
// Mermaid diagrams are rendered by loading mermaid from a CDN while the page is built.
const path = require("path");
const fs = require("fs");
const tools = process.env.A3_TOOLS || __dirname;
const puppeteer = require(path.join(tools, "node_modules", "puppeteer-core"));
const { marked } = require(path.join(tools, "node_modules", "marked"));

const DIR = path.join(__dirname, "..");
const ORDER = [
  "00_cover.md", "01_system_and_semantic_map.md", "02_risk_register.md", "03_evaluation_plan_and_results.md",
  "04_failure_analysis.md", "05_oversight_and_boundaries.md", "06_red_team_log.md", "07_system_card.md",
  "08_readiness_decisions.md", "A_dossier_snapshot.md", "F_team_contributions.md",
];
const OUT = path.join(DIR, "CSCI4150_A3_Citi_Bike_Rebalancer.pdf");

function expand(md) {
  return md.replace(/<!--\s*include:\s*(.+?)\s*-->/g, (_, rel) => fs.readFileSync(path.join(DIR, rel), "utf8"));
}

function toHtml() {
  const parts = ORDER.map((f) => {
    let html = marked.parse(expand(fs.readFileSync(path.join(DIR, f), "utf8")));
    html = html.replace(/<pre><code class="language-mermaid">([\s\S]*?)<\/code><\/pre>/g, (_, code) => {
      const text = code.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#39;/g, "'");
      return `<div class="mermaid">${text.replace(/</g, "&lt;")}</div>`;
    });
    return `<section class="doc ${f.startsWith("00_") ? "cover" : ""}">${html}</section>`;
  });
  return `<!doctype html><html><head><meta charset="utf-8"><base href="file:///${DIR.replace(/\\/g, "/")}/">
<title>CSCI 4150 A3 - Citi Bike Rebalancer</title>
<style>
  body { font: 10.5pt/1.42 "Segoe UI", system-ui, sans-serif; color: #111; margin: 0; }
  section.doc { page-break-before: always; }
  section.doc:first-child { page-break-before: avoid; }
  h1 { font-size: 20pt; margin: 0 0 8pt; color: #7a1631; }
  h2 { font-size: 14pt; margin: 14pt 0 6pt; color: #1f3a5f; }
  h3 { font-size: 11.5pt; margin: 12pt 0 4pt; }
  table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 8.6pt; page-break-inside: auto; }
  tr { page-break-inside: avoid; }
  th, td { border: 1px solid #c9ced6; padding: 3pt 5pt; vertical-align: top; text-align: left; }
  th { background: #1f3a5f; color: #fff; font-weight: 600; }
  tr:nth-child(even) td { background: #f6f7f9; }
  code { font: 8.6pt Consolas, monospace; background: #f0f1f4; padding: 0 2pt; }
  blockquote { margin: 8pt 0; padding: 6pt 10pt; border-left: 4px solid #7a1631; background: #f7eef1; }
  blockquote h2 { margin: 2pt 0; color: #7a1631; }
  img { max-width: 100%; border: 1px solid #d5d8de; }
  .mermaid { text-align: center; margin: 8pt 0; }
  .mermaid svg { max-width: 100%; height: auto; }
  .sysmap { display: flex; align-items: stretch; gap: 2pt; margin: 8pt 0 6pt; }
  .sysmap .col { flex: 1; min-width: 0; border: 1px solid #c9ced6; border-radius: 6px; padding: 4pt; background: #fafbfc; }
  .sysmap .colhead { font-weight: 700; font-size: 8.5pt; color: #fff; background: #1f3a5f; border-radius: 4px; padding: 3pt 4pt; margin-bottom: 4pt; }
  .sysmap .c4 .colhead { background: #7a1631; } .sysmap .c5 .colhead { background: #2f6b3f; }
  .sysmap .card { font-size: 8pt; border: 1px solid #d5d8de; background: #fff; border-radius: 4px; padding: 3pt 4pt; margin-bottom: 3pt; }
  .sysmap small { color: #555; font-size: 7pt; }
  .sysmap .arrow { align-self: center; font-size: 12pt; color: #888; }
  .cover h1 { font-size: 17pt; } .cover h2 { font-size: 24pt; color: #111; margin-top: 4pt; }
</style>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.min.js"></script>
</head><body>${parts.join("\n")}
<script>mermaid.initialize({ startOnLoad: false, securityLevel: "loose" });
mermaid.run().then(() => { window.done = true; }, (e) => { window.err = String(e); window.done = true; });</script>
</body></html>`;
}

(async () => {
  const html = toHtml();
  const htmlPath = path.join(__dirname, "report.html");
  fs.writeFileSync(htmlPath, html);
  const browser = await puppeteer.launch({ executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe", headless: "new", args: ["--allow-file-access-from-files"] });
  const page = await browser.newPage();
  await page.setViewport({ width: 1100, height: 1400 });
  await page.goto("file:///" + htmlPath.replace(/\\/g, "/"), { waitUntil: "networkidle0", timeout: 90000 });
  await page.waitForFunction(() => window.done, { timeout: 60000 });
  const err = await page.evaluate(() => window.err || null);
  const broken = await page.evaluate(() => [...document.images].filter((i) => !i.naturalWidth).map((i) => i.getAttribute("src")));
  if (err || broken.length) console.log("WARNING mermaid error:", err, "broken images:", broken);
  await page.pdf({
    path: OUT, format: "Letter", printBackground: true, margin: { top: "0.6in", bottom: "0.7in", left: "0.6in", right: "0.6in" },
    displayHeaderFooter: true, headerTemplate: "<span></span>",
    footerTemplate: '<div style="font:8px Segoe UI;color:#666;width:100%;text-align:center">CSCI 4150 · Fall 2026 · A3 Evaluation, Risk &amp; System Readiness Review · Citi Bike Rebalancer · page <span class="pageNumber"></span> of <span class="totalPages"></span></div>',
  });
  await browser.close();
  console.log("wrote", OUT);
})().catch((e) => { console.error(e); process.exit(1); });
