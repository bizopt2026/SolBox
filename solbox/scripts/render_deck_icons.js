// 제안서 아이콘 그리기 (개발용, 제안서 스킬 3). 앱은 이 스크립트를 부르지 않는다.
//   node scripts/render_deck_icons.js <lucide-static 패키지의 icons 폴더>
// app/deck_icons.py 의 ICONS 이름마다 흰색·슬레이트(#4A6580) 128px PNG 를 app/static/deck_icons/{white,slate}/ 에 쓴다.
// lucide-static 은 npm 에서 받는다 (ISC 라이선스, 라이선스 글은 app/static/deck_icons/LICENSE-lucide.txt).
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const SRC = process.argv[2];
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "app", "static", "deck_icons");
const py = fs.readFileSync(path.join(ROOT, "app", "deck_icons.py"), "utf-8");
const body = py.slice(py.indexOf("ICONS: dict[str, str] = {"), py.indexOf("DEFAULT_ICON"));
const names = [...body.matchAll(/"([a-z0-9-]+)":/g)].map((m) => m[1]);
const TONES = { white: "#FFFFFF", slate: "#4A6580" };
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 128, height: 128 }, deviceScaleFactor: 1 });
  for (const [tone, color] of Object.entries(TONES)) {
    fs.mkdirSync(path.join(OUT, tone), { recursive: true });
    for (const n of names) {
      const svg = fs.readFileSync(path.join(SRC, `${n}.svg`), "utf-8").replace(/<!--[\s\S]*?-->/g, "")
        .replace('width="24"', 'width="128"').replace('height="24"', 'height="128"').replace(/currentColor/g, color).replace('stroke-width="2"', 'stroke-width="1.8"');
      await p.setContent(`<html><body style="margin:0;background:transparent">${svg}</body></html>`);
      await p.screenshot({ path: path.join(OUT, tone, `${n}.png`), omitBackground: true, clip: { x: 0, y: 0, width: 128, height: 128 } });
    }
  }
  console.log(names.length);
  await b.close();
})();
