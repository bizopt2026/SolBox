// 표지 그림 SVG → PNG (개발용, 제안서 스킬 2). 앱은 이 스크립트를 부르지 않는다.
//   node scripts/render_deck_art.js     # app/static/deck_art/*.svg 를 모두 1640×2160 PNG 로
// Playwright(Chromium)가 있는 개발 환경에서만 돌린다. SVG 를 고치면 PNG 를 다시 만들어 함께 커밋한다.
const fs = require("fs");
const path = require("path");
const { pathToFileURL } = require("url");
const { chromium } = require("playwright");

const ART_DIR = path.resolve(__dirname, "..", "app", "static", "deck_art");

(async () => {
  const files = fs.readdirSync(ART_DIR).filter((f) => f.endsWith(".svg")).sort();
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 820, height: 1080 }, deviceScaleFactor: 2 });
  for (const f of files) {
    const svg = path.join(ART_DIR, f);
    await page.goto(pathToFileURL(svg).href);
    const png = svg.replace(/\.svg$/, ".png");
    await page.screenshot({ path: png, clip: { x: 0, y: 0, width: 820, height: 1080 } });
    console.log(path.basename(png));
  }
  await browser.close();
})();
