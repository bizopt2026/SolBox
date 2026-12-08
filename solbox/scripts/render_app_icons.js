// 앱 설치 아이콘 그리기 (개발용, PC·휴대폰 "앱으로 설치"). 앱은 이 스크립트를 부르지 않는다.
//   node scripts/render_app_icons.js
// 사이드 메뉴 로고(base.html 의 상자 그림)와 같은 모양을 app/static/icons/ 에 PNG 로 쓴다:
//   icon-192.png·icon-512.png (모서리 둥근 파란 판), maskable-512.png (가장자리까지 채운 판, 그림은 가운데 안전 영역 안),
//   apple-touch-icon.png (180px, 아이폰은 모서리를 스스로 깎으므로 네모 판)
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const OUT = path.resolve(__dirname, "..", "app", "static", "icons");
const MARK = '<path d="M2.5 8v4.5a1.5 1.5 0 0 0 1.5 1.5h8a1.5 1.5 0 0 0 1.5-1.5V8M1.5 8h13" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/>'
  + '<rect x="5.5" y="1.8" width="5" height="4.6" rx="1" fill="#fff"/>';
// 판 위의 그림 크기(판 한 변에 대한 비율)와 모서리 둥글기
const ICONS = [
  { name: "icon-192.png", size: 192, radius: 0.22, mark: 0.6 },
  { name: "icon-512.png", size: 512, radius: 0.22, mark: 0.6 },
  { name: "maskable-512.png", size: 512, radius: 0, mark: 0.46 },
  { name: "apple-touch-icon.png", size: 180, radius: 0, mark: 0.56 },
];
(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch();
  for (const ic of ICONS) {
    const p = await b.newPage({ viewport: { width: ic.size, height: ic.size }, deviceScaleFactor: 1 });
    const s = ic.size, m = s * ic.mark, off = (s - m) / 2;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${s}" height="${s}" viewBox="0 0 ${s} ${s}">`
      + `<rect width="${s}" height="${s}" rx="${s * ic.radius}" fill="#2447d6"/>`
      + `<g transform="translate(${off} ${off}) scale(${m / 16})">${MARK}</g></svg>`;
    await p.setContent(`<html><body style="margin:0;background:transparent">${svg}</body></html>`);
    await p.screenshot({ path: path.join(OUT, ic.name), omitBackground: true, clip: { x: 0, y: 0, width: s, height: s } });
    await p.close();
  }
  await b.close();
  console.log(ICONS.length);
})();
