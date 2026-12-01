// 표지 그림 그리기 (개발용, 제안서 스킬 2). 앱은 이 스크립트를 부르지 않는다.
//   node scripts/render_deck_art.js            # 19종 모두 app/static/deck_art/<id>.jpg (2400×1350)
//   node scripts/render_deck_art.js solar ess  # 고른 것만
// Playwright(Chromium)가 있는 개발 환경에서만 돌린다. 그림 목록은 app/deck_art.py 의 ARTS 와 같아야 한다 (시험이 본다).
const path = require("path");
const { pathToFileURL } = require("url");
const { chromium } = require("playwright");
const IDS = ("building-energy hvac solar ess power-grid metering-iot telecom-5g fiber datacenter ai-platform " +
  "streetlight smart-city cctv-control road-its railway safety-disaster smart-factory water engineering").split(" ");
const OUT = path.resolve(__dirname, "..", "app", "static", "deck_art");
const PAGE = pathToFileURL(path.join(__dirname, "deck_art", "kv.html")).href;
const W = 2400, H = 1350;
(async () => {
  const ids = process.argv.slice(2).length ? process.argv.slice(2) : IDS;
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
  for (const id of ids) {
    await p.goto(`${PAGE}?k=${id}&w=${W}&h=${H}`);
    await p.waitForFunction(() => document.title === "done");
    await p.screenshot({ path: path.join(OUT, `${id}.jpg`), type: "jpeg", quality: 86, clip: { x: 0, y: 0, width: W, height: H } });
    console.log(id);
  }
  await b.close();
})();
