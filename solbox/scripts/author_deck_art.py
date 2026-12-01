"""표지 그림 19종 SVG 원본을 쓰는 개발용 스크립트 (제안서 스킬 2). 앱은 부르지 않는다.

    python scripts/author_deck_art.py app/static/deck_art   # SVG 19개를 다시 쓴다
    node scripts/render_deck_art.js                      # 그다음 PNG 를 다시 만든다
"""
import math, sys
from pathlib import Path

OUT = Path(sys.argv[1])
W, G, R, D, M = "#D9D9D9", "#8F8F93", "#C00000", "#2B2B2D", "#706F6F"

def frame(label, body, chart_label, chart, ground=True):
    g = f'<path d="M90 820H760" stroke="{M}" stroke-width="2.5"/>' if ground else ""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="820" height="1080" viewBox="0 0 820 1080">
<defs><pattern id="g" width="40" height="40" patternUnits="userSpaceOnUse"><path d="M40 0H0V40" fill="none" stroke="#3A3A3D" stroke-width="1"/></pattern></defs>
<rect width="820" height="1080" fill="{D}"/><rect width="820" height="1080" fill="url(#g)"/>
<text x="90" y="200" fill="{M}" font-size="18" letter-spacing="3" font-family="sans-serif">{label}</text>
{body}
{g}
<text x="90" y="910" fill="{G}" font-size="16" letter-spacing="2" font-family="sans-serif">{chart_label}</text>
{chart}
</svg>
'''

def line(d, c=W, w=2.5, extra=""):
    return f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round" {extra}/>'
def dash(d, c=R, w=1.6):
    return line(d, c, w, 'stroke-dasharray="6 7"')
def dot(x, y, r=8, c=R):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}"/>'
def ring(x, y, r, c=W, w=2.5, fill=D):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" stroke="{c}" stroke-width="{w}"/>'
def rect(x, y, w, h, c=W, sw=2.5, fill="none"):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" stroke="{c}" stroke-width="{sw}"/>'
def word(x, y, s, size=22, c="#FFFFFF", anchor="middle", weight=800):
    return f'<text x="{x}" y="{y}" fill="{c}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" font-family="sans-serif">{s}</text>'

# --- 아래 도표들 (y 930~1030) ---
def chart_decline():
    return (line("M90 960 C200 940 260 950 330 958 S470 1000 560 1010 S700 1022 760 1024", "#FFFFFF", 3)
            + line("M90 960 C200 940 260 950 330 958 S470 960 560 950 S700 962 760 958", M, 2, 'stroke-dasharray="5 7"')
            + line("M740 966V1012", R, 3) + line("M732 1002L740 1014L748 1002", R, 3))
def chart_bars(vals, hi=None):
    out, n = [], len(vals)
    bw = 560 / n
    for i, v in enumerate(vals):
        h = 90 * v
        out.append(f'<rect x="{100 + i * bw + bw * 0.25:.1f}" y="{1030 - h:.1f}" width="{bw * 0.5:.1f}" height="{h:.1f}" fill="{R if i == hi else M}"/>')
    return line("M90 1030H760", G, 1.5) + "".join(out)
def chart_curve(points, c="#FFFFFF"):
    d = "M" + " L".join(f"{x} {y}" for x, y in points)
    return line(d, c, 3)
def chart_bell():
    pts = [(90 + i * 670 / 40, 1030 - 90 * math.exp(-((i - 20) / 8) ** 2)) for i in range(41)]
    return line("M90 1030H760", G, 1.5) + chart_curve([(round(x, 1), round(y, 1)) for x, y in pts]) + dot(425, 940, 7)
def chart_wave(amp=22, base=985, period=80, c="#FFFFFF"):
    pts = [(90 + i * 670 / 60, round(base - amp * math.sin(i / 60 * 670 / period * 2 * math.pi), 1)) for i in range(61)]
    return chart_curve([(round(x, 1), y) for x, y in pts], c)
def chart_threshold():
    pts = [(90, 1010), (200, 1004), (300, 1012), (400, 1000), (470, 1006), (520, 950), (560, 1002), (660, 1008), (760, 1004)]
    return line("M90 965H760", R, 1.6, 'stroke-dasharray="6 7"') + chart_curve(pts) + dot(520, 950, 8)
def chart_steps():
    return line("M90 1010H220V960H360V1010H500V960H640V1010H760", "#FFFFFF", 3) + line("M90 985H760", G, 1.5, 'stroke-dasharray="4 8"')
def chart_flat_high():
    return line("M90 1030H760", G, 1.5) + line("M90 950H760", "#FFFFFF", 3) + "".join(dot(x, 950, 5, R) for x in (200, 400, 600))
def chart_rise():
    return chart_curve([(90, 1025), (200, 1015), (310, 998), (420, 985), (530, 965), (640, 950), (760, 938)]) + dot(760, 938, 7)

ARTS = {}

# 1 building-energy
b = [rect(150, 380, 300, 440), line("M130 380H470")]
b += [line(f"M150 {y}H450", G, 1.5) for y in (460, 540, 620, 700, 780)]
b += [line(f"M{x} 380V820", G, 1.5) for x in (225, 300, 375)]
b += [rect(270, 740, 60, 80, fill=D)]
b += [dash("M187 500L560 300"), dash("M337 580L560 300"), dash("M412 740L560 300")]
b += [dot(187, 500, 9), dot(337, 580, 9), dot(412, 740, 9), ring(560, 300, 46), word(560, 309, "AI", 26)]
b += [line("M600 820V600Q600 570 630 570H670"), line("M650 570H690", W, 6), line("M640 585L700 680", R, 1.5), line("M675 585L740 680", R, 1.5, 'opacity=".45"')]
ARTS["building-energy"] = frame("PUBLIC BUILDING · ENERGY", "".join(b), "ENERGY USE", chart_decline())

# 2 hvac
b = [rect(170, 470, 360, 350), line("M150 470H550")]
b += [line(f"M170 {y}H530", G, 1.5) for y in (585, 700)]
b += [rect(230, 360, 240, 110), ring(300, 415, 38), ring(400, 415, 38)]
for cx in (300, 400):
    for a in (0, 120, 240):
        r = math.radians(a)
        b.append(line(f"M{cx} 415L{cx + 30 * math.cos(r):.1f} {415 + 30 * math.sin(r):.1f}", W, 2))
b += [line("M470 400H600V640H530", W, 2.5), line("M600 520H530", G, 1.5)]
b += [dash("M200 640C260 610 320 670 380 640S480 610 510 640"), dash("M200 760C260 730 320 790 380 760S480 730 510 760")]
b += [dot(250, 640, 7), dot(430, 760, 7), word(640, 520, "AHU", 18, G, "start", 600)]
ARTS["hvac"] = frame("HVAC · AIR CONDITIONING", "".join(b), "INDOOR TEMPERATURE", line("M90 970H760", G, 1, 'stroke-dasharray="3 6"') + line("M90 995H760", G, 1, 'stroke-dasharray="3 6"') + chart_wave(10, 983, 120))

# 3 solar
b = [ring(620, 330, 52, W, 2.5)]
for a in range(0, 360, 30):
    r = math.radians(a)
    b.append(line(f"M{620 + 70 * math.cos(r):.1f} {330 + 70 * math.sin(r):.1f}L{620 + 92 * math.cos(r):.1f} {330 + 92 * math.sin(r):.1f}", W, 2))
for row, (y0, x0) in enumerate(((560, 120), (680, 170))):
    for k in range(3):
        x = x0 + k * 160
        b.append(f'<path d="M{x} {y0 + 70}L{x + 40} {y0}H{x + 170}L{x + 130} {y0 + 70}Z" fill="none" stroke="{W}" stroke-width="2.5"/>')
        b.append(line(f"M{x + 20} {y0 + 35}H{x + 150}", G, 1.2))
        b.append(line(f"M{x + 85} {y0}L{x + 65} {y0 + 70}", G, 1.2))
        b.append(line(f"M{x + 65} {y0 + 70}V820", G, 1.5))
b += [rect(640, 700, 80, 120), word(680, 768, "INV", 16, G, "middle", 600), dash("M560 330L330 560"), dot(330, 560, 8), dash("M680 700V560L760 560")]
ARTS["solar"] = frame("SOLAR · RENEWABLE POWER", "".join(b), "DAILY GENERATION", chart_bell())

# 4 ess
b = []
for k in range(4):
    x = 130 + k * 130
    b += [rect(x, 420, 100, 400)]
    b += [line(f"M{x} {y}H{x + 100}", G, 1.5) for y in range(480, 820, 60)]
    lvl = (0.9, 0.7, 0.85, 0.55)[k]
    b.append(f'<rect x="{x + 38}" y="{400 - 70 * lvl:.0f}" width="24" height="{70 * lvl:.0f}" fill="{R}"/>')
    b.append(rect(x + 34, 326, 32, 74, G, 1.5))
b += [dash("M180 420V380H710"), dash("M700 380V320"), rect(660, 250, 80, 70), word(700, 293, "PCS", 18, G, "middle", 600)]
ARTS["ess"] = frame("ESS · ENERGY STORAGE", "".join(b), "CHARGE / DISCHARGE", chart_steps())

# 5 power-grid
b = [line("M250 820L310 330L370 820"), line("M268 680H352M285 540H335M298 430H322", G, 2)]
b += [line("M268 680L335 540M352 680L285 540M285 540L322 430M335 540L298 430", G, 1.5)]
b += [line("M200 380H420", W, 3), line("M220 380V400M400 380V400", W, 2)]
b += [line("M420 380C500 420 560 420 620 400", W, 1.8), line("M200 380C140 410 110 420 90 425", W, 1.8)]
b += [rect(520, 600, 110, 160), rect(650, 640, 80, 120), line("M545 600V560M605 600V560M690 640V600", W, 2)]
b += [line(f"M520 {y}H630", G, 1.5) for y in (650, 700)]
b += [dot(470, 412, 7), dot(150, 412, 7), dot(575, 680, 7), dash("M575 680H690V700")]
ARTS["power-grid"] = frame("POWER GRID · SUBSTATION", "".join(b), "LOAD", chart_curve([(90, 990), (180, 970), (270, 985), (360, 955), (450, 965), (540, 945), (630, 960), (760, 950)]))

# 6 metering-iot
b = []
for k, x in enumerate((120, 330, 540)):
    b.append(f'<path d="M{x} 820V640L{x + 80} 570L{x + 160} 640V820Z" fill="none" stroke="{W}" stroke-width="2.5"/>')
    b.append(rect(x + 60, 730, 40, 90, G, 1.8))
    b += [ring(x + 125, 690, 18, W, 2), dot(x + 125, 690, 5)]
    for r in (30, 46):
        b.append(line(f"M{x + 125 - r * 0.7:.1f} {690 - r * 0.7:.1f}A{r} {r} 0 0 1 {x + 125 + r * 0.7:.1f} {690 - r * 0.7:.1f}", R, 1.6))
b += [line("M410 470V330", W, 2.5), line("M380 470H440", W, 2.5), ring(410, 320, 14, W, 2)]
for r in (40, 70, 100):
    b.append(line(f"M{410 - r * 0.7:.1f} {320 - r * 0.7:.1f}A{r} {r} 0 0 1 {410 + r * 0.7:.1f} {320 - r * 0.7:.1f}", R, 1.6, 'opacity=".8"'))
b += [dash("M245 650L410 470"), dash("M455 650L410 470"), dash("M665 650L410 470")]
ARTS["metering-iot"] = frame("SMART METERING · IoT", "".join(b), "READINGS PER HOUR", chart_bars([.5, .65, .55, .8, .7, .9, .75, .85], 5))

# 7 telecom-5g
b = [line("M410 820L380 400H440L410 820"), line("M380 400L360 820M440 400L460 820", G, 1.5)]
b += [line(f"M{368 + (y - 400) * -0.0:.0f} {y}H{452}", G, 1.5) for y in (520, 640, 760)]
b += [rect(350, 330, 26, 80), rect(444, 330, 26, 80), rect(397, 310, 26, 80)]
for r, op in ((40, "1"), (65, ".75"), (90, ".5"), (115, ".3")):
    b.append(line(f"M{410 - r * 0.85:.1f} {320 - r * 0.53:.1f}A{r} {r} 0 0 1 {410 + r * 0.85:.1f} {320 - r * 0.53:.1f}", R, 1.8, f'opacity="{op}"'))
for x, y in ((150, 700), (640, 660), (700, 760), (200, 560)):
    b += [rect(x - 14, y - 24, 28, 48, W, 2), dot(x, y + 14, 3, W)]
b += [dash("M150 676L380 450", G), dash("M640 636L440 450", G)]
ARTS["telecom-5g"] = frame("5G · WIRELESS NETWORK", "".join(b), "THROUGHPUT", chart_bars([.35, .45, .5, .62, .7, .82, .95], 6))

# 8 fiber
b = [line("M90 560H760", M, 2.5), word(90, 545, "", 1)]
b += [line("M90 620C250 620 300 700 420 700S620 640 760 660", W, 2.5), line("M90 650C240 650 300 740 420 740S620 690 760 700", G, 1.8)]
b += [line("M90 680C230 680 300 780 420 780S620 740 760 745", W, 2.5)]
b += [rect(380, 660, 80, 140, W, 2.5, D), word(420, 738, "SPL", 16, G, "middle", 600)]
b += [rect(120, 380, 120, 180), rect(580, 400, 120, 160), line("M180 560V620M640 560V660", W, 2)]
for y in (420, 460, 500):
    b += [line(f"M140 {y}H220", G, 1.5), dot(210, y, 5), line(f"M600 {y + 20}H680", G, 1.5), dot(670, y + 20, 5)]
b += [dash("M240 470C400 330 450 330 580 480")]
ARTS["fiber"] = frame("FIBER OPTIC NETWORK", "".join(b), "SIGNAL", chart_wave(22, 985, 130))

# 9 datacenter
b = []
for k in range(5):
    x = 110 + k * 125
    b.append(rect(x, 400, 100, 420))
    for j in range(9):
        y = 420 + j * 44
        b.append(line(f"M{x + 12} {y + 18}H{x + 70}", G, 1.5))
        b.append(dot(x + 84, y + 18, 4.5, R if (j + k) % 4 == 0 else "#5A5A5E"))
b += [line("M110 360H710", W, 2), dash("M160 360V320H660V360", G), word(410, 305, "COOLING", 16, G, "middle", 600)]
ARTS["datacenter"] = frame("DATA CENTER · INFRASTRUCTURE", "".join(b), "UPTIME", chart_flat_high())

# 10 ai-platform
layers = [(170, [380, 480, 580, 680]), (330, [330, 430, 530, 630, 730]), (490, [380, 480, 580, 680]), (650, [480, 580])]
b = []
for (x1, ys1), (x2, ys2) in zip(layers, layers[1:]):
    for y1 in ys1:
        for y2 in ys2:
            b.append(line(f"M{x1} {y1}L{x2} {y2}", G, 1, 'opacity=".7"'))
for li, (x, ys) in enumerate(layers):
    for yi, y in enumerate(ys):
        b.append(ring(x, y, 16, W, 2.5) if not (li == 3 and yi == 0) else ring(x, y, 16, R, 3))
b += [dash("M666 480H740"), dot(745, 480, 7)]
b += [f'<ellipse cx="110" cy="420" rx="26" ry="9" fill="none" stroke="{W}" stroke-width="2"/>', line("M84 420V500A26 9 0 0 0 136 500V420", W, 2)]
ARTS["ai-platform"] = frame("AI · DATA PLATFORM", "".join(b), "MODEL ACCURACY", chart_rise())

# 11 streetlight
b = [line("M90 820L330 520H490L760 820", M, 2)]
b += [line("M410 540V820", G, 2, 'stroke-dasharray="18 22"')]
for x, h, s in ((170, 360, 1.0), (300, 270, 0.75), (520, 270, 0.75), (650, 360, 1.0)):
    top = 820 - h
    side = -1 if x > 410 else 1
    b += [line(f"M{x} 820V{top}Q{x} {top - 20} {x + side * 30 * s:.0f} {top - 20}H{x + side * 60 * s:.0f}"), line(f"M{x + side * 45 * s:.0f} {top - 20}H{x + side * 75 * s:.0f}", W, 6 * s)]
    b.append(f'<path d="M{x + side * 50 * s:.0f} {top - 14}L{x + side * 20 * s:.0f} {top + 120 * s:.0f}H{x + side * 110 * s:.0f}Z" fill="{R}" opacity=".18"/>')
b += [ring(410, 330, 40), word(410, 338, "CTRL", 17), dash("M380 355L180 450"), dash("M440 355L640 450"), dash("M410 370V480")]
ARTS["streetlight"] = frame("SMART STREETLIGHT", "".join(b), "DIMMING BY HOUR", chart_curve([(90, 945), (230, 945), (300, 990), (520, 1010), (600, 990), (680, 945), (760, 945)]))

# 12 smart-city
b = []
for x, w, h in ((100, 80, 260), (190, 70, 380), (270, 90, 200), (370, 80, 330), (460, 100, 240), (570, 70, 420), (650, 100, 300)):
    b.append(rect(x, 820 - h, w, h))
    b += [line(f"M{x} {y}H{x + w}", G, 1.2) for y in range(820 - h + 40, 820, 50)]
b += [ring(410, 300, 44, R, 3), word(410, 309, "HUB", 18)]
for x, y in ((225, 440), (415, 490), (605, 400), (150, 560), (700, 520)):
    b += [dash(f"M410 300L{x} {y}"), dot(x, y, 7)]
ARTS["smart-city"] = frame("SMART CITY PLATFORM", "".join(b), "SERVICE USAGE", chart_bars([.4, .5, .58, .55, .7, .78, .88], 6))

# 13 cctv-control
b = []
for x, y, flip in ((170, 420, 1), (650, 380, -1)):
    b += [line(f"M{x} 820V{y + 40}"), line(f"M{x} {y + 40}L{x + flip * 40} {y + 20}")]
    b.append(f'<path d="M{x + flip * 20} {y}H{x + flip * 110}V{y + 40}H{x + flip * 20}Z" fill="none" stroke="{W}" stroke-width="2.5"/>')
    b += [dot(x + flip * 95, y + 20, 6), f'<path d="M{x + flip * 110} {y + 5}L{x + flip * 230} {y - 50}V{y + 140}Z" fill="{R}" opacity=".14"/>']
b += [rect(290, 560, 240, 180, W, 2.5)]
for i in range(3):
    for j in range(2):
        b.append(rect(305 + i * 75, 575 + j * 80, 64, 68, G, 1.5))
b += [dot(336, 610, 5), line("M410 740V790M360 790H460")]
b += [dash("M280 460L330 560"), dash("M540 420L490 560")]
ARTS["cctv-control"] = frame("CCTV · INTEGRATED CONTROL", "".join(b), "EVENTS", line("M90 1025H760", G, 1.5) + "".join(f'<rect x="{x}" y="{1025 - h}" width="6" height="{h}" fill="{R if h > 50 else M}"/>' for x, h in zip(range(100, 760, 22), [10, 14, 8, 20, 12, 60, 18, 9, 11, 16, 8, 70, 14, 10, 12, 9, 22, 13, 8, 10, 55, 12, 9, 14, 11, 8, 15, 10, 12, 9])))

# 14 road-its
b = [line("M90 820L360 480M760 820L460 480", W, 2.5), line("M410 480V820", W, 2, 'stroke-dasharray="26 22"')]
b += [line("M250 820L385 480M570 820L435 480", G, 1.5, 'stroke-dasharray="14 16"')]
b += [rect(260, 700, 70, 50), rect(470, 620, 56, 40), rect(350, 560, 40, 30)]
b += [line("M650 820V360H560"), rect(500, 330, 60, 130, W, 2.5), dot(530, 355, 11), ring(530, 395, 11, G, 2), ring(530, 435, 11, G, 2)]
b += [f'<rect x="230" y="770" width="120" height="14" fill="none" stroke="{R}" stroke-width="2" stroke-dasharray="6 5"/>', dash("M290 770L560 460")]
ARTS["road-its"] = frame("ROAD · ITS", "".join(b), "TRAFFIC FLOW", chart_wave(18, 980, 110))

# 15 railway
b = [line("M150 820L380 470M670 820L440 470", W, 3)]
for i in range(9):
    t = i / 8
    y = 820 - 350 * t ** 0.85
    half = 260 * (1 - t) + 30
    b.append(line(f"M{410 - half:.0f} {y:.0f}H{410 + half:.0f}", G, 2 * (1 - t) + 0.8))
b += [line("M140 820V330M680 820V330", W, 2.5), line("M140 360H680", W, 2), line("M140 330L240 360M680 330L580 360", G, 1.5)]
b += [rect(320, 560, 180, 160, W, 2.5, D), rect(345, 585, 130, 60, G, 1.8), dot(345, 690, 8, "#FFFFFF"), dot(475, 690, 8, "#FFFFFF")]
b += [line("M720 820V470"), rect(700, 400, 40, 80), dot(720, 420, 9), ring(720, 455, 9, G, 2)]
ARTS["railway"] = frame("RAILWAY · SIGNALLING", "".join(b), "TIMETABLE", chart_steps())

# 16 safety-disaster
b = [f'<path d="M90 820L250 520L380 600L520 420L760 820Z" fill="none" stroke="{W}" stroke-width="2.5"/>']
b += [line("M180 690L300 620L430 700L560 560L680 700", G, 1.5, 'stroke-dasharray="10 10"')]
for x, y in ((250, 560), (380, 640), (520, 470), (620, 640)):
    b += [line(f"M{x} {y}V{y - 40}"), dot(x, y - 48, 8)]
b += [f'<path d="M610 260L690 400H530Z" fill="none" stroke="{R}" stroke-width="3"/>', line("M610 305V355", R, 4), dot(610, 378, 4)]
for r in (40, 70, 100):
    b.append(line(f"M{520 - r * 0.8:.0f} {420 - r * 0.6:.0f}A{r} {r} 0 0 1 {520 + r * 0.8:.0f} {420 - r * 0.6:.0f}", R, 1.6, 'opacity=".7"'))
ARTS["safety-disaster"] = frame("SAFETY · EARLY WARNING", "".join(b), "SENSOR LEVEL", chart_threshold())

# 17 smart-factory
b = [rect(110, 700, 600, 30), line("M110 760H710", G, 1.5)]
for x in range(130, 710, 60):
    b.append(ring(x, 745, 12, G, 1.5))
for x in (170, 330, 490):
    b.append(rect(x, 640, 70, 60, W, 2.5))
b += [line("M600 700V600L650 520L590 450"), ring(600, 600, 14), ring(650, 520, 12), line("M590 450L560 470M590 450L570 420", W, 3)]
b += [rect(150, 360, 220, 200), line("M150 420H370", G, 1.5), rect(180, 445, 60, 80, G, 1.5), rect(270, 445, 70, 40, G, 1.5)]
b += [dot(205, 660, 7), dot(365, 660, 7), dot(650, 520, 7), dash("M205 660L300 560"), dash("M650 520L370 460")]
ARTS["smart-factory"] = frame("SMART FACTORY", "".join(b), "OVERALL EQUIPMENT EFFECTIVENESS", chart_bars([.55, .6, .58, .68, .74, .8, .86], 6))

# 18 water
b = [rect(110, 470, 160, 220), line("M110 540H270", G, 1.5), f'<path d="M110 560Q150 545 190 560T270 560" fill="none" stroke="{R}" stroke-width="1.6"/>']
b += [f'<ellipse cx="190" cy="470" rx="80" ry="16" fill="{D}" stroke="{W}" stroke-width="2.5"/>']
b += [rect(450, 620, 140, 70), rect(610, 620, 110, 70), line("M450 650H590M610 650H720", G, 1.5)]
b += [line("M270 640H360V700H450", W, 6), ring(360, 640, 26), line("M590 680H610", W, 6), line("M720 680H760", W, 6)]
b += [line("M90 760H760", G, 1.5), line("M150 760V690M600 760V690", W, 4)]
b += [dash("M290 640H340"), dash("M380 700H440"), dash("M600 680H620"), dot(360, 640, 7)]
ARTS["water"] = frame("WATER · TREATMENT", "".join(b), "RESERVOIR LEVEL", chart_wave(16, 980, 160))

# 19 engineering — 기본 그림: NW·NI·데이터센터·MEP·SI·플랫폼을 한데 묶는 통합 구성도 (건축 평면도가 아니다)
def tag(x, y, s):
    return word(x, y, s, 14, G, "middle", 600)
b = []
# 가운데: SI 통합 허브 (두 겹 고리)
b += [ring(410, 560, 62, R, 3), ring(410, 560, 44, W, 2), word(410, 568, "SI", 26)]
# 위: 플랫폼 (대시보드 창)
b += [rect(300, 250, 220, 140), line("M300 280H520", W, 2), dot(318, 265, 4, G), dot(334, 265, 4, G), dot(350, 265, 4, G)]
b += [f'<rect x="{x}" y="{380 - h}" width="18" height="{h}" fill="{c}"/>' for x, h, c in ((322, 40, M), (352, 62, M), (382, 50, M), (412, 80, R))]
b += [line("M450 360L475 330L500 342L510 310", W, 2), tag(410, 410, "PLATFORM")]
# 왼쪽 위: 데이터센터 (랙 두 대)
for x in (110, 175):
    b.append(rect(x, 300, 52, 170))
    b += [line(f"M{x + 8} {y}H{x + 36}", G, 1.5) for y in range(322, 460, 22)]
    b += [dot(x + 43, y, 3.5, R if (y // 22) % 3 == 0 else "#5A5A5E") for y in range(322, 460, 22)]
b.append(tag(168, 495, "DATA CENTER"))
# 오른쪽 위: 네트워크 장비 (스위치 두 단 + 포트)
for y in (300, 360):
    b.append(rect(600, y, 140, 40))
    b += [rect(612 + k * 20, y + 12, 12, 16, G, 1.2) for k in range(5)]
    b.append(dot(724, y + 20, 5))
b.append(tag(670, 425, "NETWORK"))
# 오른쪽 아래: NI (노드 망)
nodes = [(600, 640), (680, 600), (740, 680), (660, 720), (720, 760)]
for (x1, y1), (x2, y2) in ((nodes[0], nodes[1]), (nodes[1], nodes[2]), (nodes[0], nodes[3]), (nodes[3], nodes[2]), (nodes[3], nodes[4]), (nodes[2], nodes[4]), (nodes[1], nodes[3])):
    b.append(line(f"M{x1} {y1}L{x2} {y2}", G, 1.5))
b += [ring(x, y, 11, W, 2) for x, y in nodes] + [dot(680, 600, 5)]
b.append(tag(670, 800, "NI"))
# 왼쪽 아래: MEP (배관·밸브 + 전기 패널 + 팬)
b += [line("M100 700H260", W, 6), line("M180 700V780", W, 6), f'<path d="M168 688L192 712M192 688L168 712" stroke="{W}" stroke-width="2.5"/>']
b += [rect(110, 600, 70, 70), f'<path d="M150 610L136 638H150L142 662L164 630H150L158 610Z" fill="{R}"/>']
b += [ring(230, 630, 28, W, 2)]
for a in (0, 120, 240):
    r = math.radians(a)
    b.append(line(f"M230 630L{230 + 22 * math.cos(r):.1f} {630 + 22 * math.sin(r):.1f}", W, 2))
b.append(tag(180, 800, "MEP"))
# 허브로 모이는 연결 (점선 = 통합)
b += [dash("M410 420V498"), dash("M227 470L360 520"), dash("M600 360L465 525"), dash("M600 640L470 585"), dash("M260 650L350 585")]
ARTS["engineering"] = frame("ENGINEERING · SYSTEM INTEGRATION", "".join(b), "PROJECT PROGRESS", chart_rise(), ground=False)

OUT.mkdir(parents=True, exist_ok=True)
for k, svg in ARTS.items():
    (OUT / f"{k}.svg").write_text(svg, encoding="utf-8")
print(len(ARTS))
