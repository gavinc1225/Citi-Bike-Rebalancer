// Captures the live-mode UI for the A3 report. Needs the dev servers (backend :8000, frontend :5173).
//   node capture_live.js   (requires puppeteer-core; set PUPPETEER_CORE to its folder if not installed here)
const path = require("path");
const puppeteer = require(process.env.PUPPETEER_CORE || "puppeteer-core");

const OUT = path.join(__dirname, "..", "img");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const browser = await puppeteer.launch({
    executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
    headless: "new",
    args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 2 });
  await page.emulateMediaFeatures([{ name: "prefers-color-scheme", value: "light" }]);
  await page.goto("http://localhost:5173", { waitUntil: "networkidle0" });
  await page.waitForFunction(() => document.body.textContent.includes("live feed"), { timeout: 30000 });
  await sleep(1500);

  await page.click("[role=combobox]");
  await page.keyboard.type("exchange place", { delay: 30 });
  await page.waitForSelector("[role=listbox] [role=option]", { timeout: 10000 });
  await page.keyboard.press("Enter");
  await sleep(300);
  const find = await page.waitForSelector("xpath/.//button[contains(., 'Find best moves')]");
  await find.click();
  await sleep(4500);
  await page.screenshot({ path: path.join(OUT, "live-plan.jpg"), type: "jpeg", quality: 82 });

  // Station sheet with live stock: click the station nearest the map centre that is drawn on the canvas.
  const summary = await page.evaluate(() => ({
    state: [...document.querySelectorAll("p")].find((p) => /will overflow/.test(p.textContent))?.textContent,
    plan: document.querySelector("section[aria-label=Plan] p")?.textContent,
  }));
  console.log(JSON.stringify(summary));
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
