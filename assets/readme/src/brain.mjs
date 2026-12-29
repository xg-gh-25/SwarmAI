import { C, T, TT, R, P, H, lamp, person, cube, bee, move, dot, page, GREEN3 } from './lib.mjs';
const S = { en: { t: 'The Brain decides the work', g: 'It is read before every task and updated after it.', cells: [['Identity', 'who it serves'], ['Knowledge', 'decisions, pitfalls'], ['Gates', 'what must hold'], ['Delivery', 'how it ships'], ['Capabilities', 'skills, tools'], ['Refresher', 'what keeps it true']], b: ['One', 'Brain'],
  pa: ['Project Agent', ['Reads the Brain,', 'splits and sends the work']], runs: 'Runs in parallel', r: ['On this computer', 'On your own machine', 'On Elastic Workers'], j: ['Checked, then kept', ['Add', 'Override', 'Withdraw']], a1: 'knowledge drives it', a2: 'lessons come back', a3: 'written back', you: 'You' },
 zh: { t: '做什么、怎么做，由 Brain 决定', g: '每个任务开工前先读它，做完再更新它', cells: [['身份', '为谁服务'], ['知识', '决定、踩过的坑'], ['关卡', '什么必须守住'], ['交付', '怎么上线'], ['能力', '技能与工具'], ['保鲜', '靠什么保持正确']], b: ['一个', 'Brain'],
  pa: ['Project Agent', ['读 Brain，拆任务，', '派出去做']], runs: '并行执行', r: ['这台电脑', '你自己的机器', 'Elastic Workers'], j: ['核对事实，再留下', ['新增', '覆盖', '撤回']], a1: '知识驱动工作', a2: '经验带回来', a3: '写回 Brain', you: '你' } };
export default (lang) => { const s = S[lang]; let b = T(60, 80, s.t, 46, C.ink, { w: 600 }) + T(60, 122, s.g, 27, C.green);
  const cx = 800, cy = 452, r = 102, g = r + 5, dx = g * Math.sqrt(3), dy = g * 1.5; b += `<circle cx="${cx}" cy="${cy}" r="300" fill="url(#halo)" opacity=".26" class="glow"/>`;
  [[-dx / 2, -dy], [dx / 2, -dy], [dx, 0], [dx / 2, dy], [-dx / 2, dy], [-dx, 0]].forEach(([x, y], i) => { b += H(cx + x, cy + y, r, C.deep, C.green, { style: `--a:${C.deep};--b:#3E7A60;animation:lit 6s ease-in-out infinite;animation-delay:${i - 6}s` }) + T(cx + x, cy + y - 1, s.cells[i][0], 29, C.ink, { a: 'middle', w: 700 }) + T(cx + x, cy + y + 32, s.cells[i][1], s.cells[i][1].length > 16 ? 18.5 : 21, '#BFD8CB', { a: 'middle' }); });
  b += H(cx, cy, r, '#2A2110', C.gold, { sw: 4 }) + TT(cx, cy - 4, s.b, 38, C.gold, { a: 'middle', w: 700, lh: 42 });
  // left: project agent under the lamp
  b += lamp(230, 216, 84, 348, { rope: 170 }) + person(230, 344, 1) + T(138, 300, s.you, 32, C.gold, { a: 'end', w: 600 }) + R(60, 366, 340, 142, '#24282D', { s: '#5A606A' }) + `<rect x="60" y="366" width="7" height="142" fill="${C.gold}"/>` + T(90, 412, s.pa[0], 31, C.ink, { w: 700 }) + TT(90, 452, s.pa[1], 25, C.dim, { lh: 34 });
  const p1 = `M${cx - dx / 2 - 30} 200C620 150 470 250 410 384`; b += P(p1, C.green, { w: 4, end: 'green' }) + move(p1, cube(0, 0, 13, GREEN3), 2, 6) + T(lang === 'en' ? 520 : 560, 178, s.a1, 26, C.green, { a: 'end' });
  // bottom left: runs
  b += T(60, 596, s.runs, 30, C.ink, { w: 700 }); s.r.forEach((t, i) => { const y = 614 + i * 62; b += R(60, y, 430, 52, '#24282D', { s: '#4A4F57' }) + T(82, y + 35, t, 26, C.ink) + `<circle cx="462" cy="${y + 26}" r="7" fill="${C.green}" class="glow"/>`; });
  const dn = 'M230 512V560'; b += P(dn, '#7C828B', { end: 'gray' }) + move('M232 508V566', bee(1), 2, 3);
  const out = 'M500 700C700 800 980 800 1190 640'; b += P(out, '#8B919A', { w: 4, end: 'gray' }) + move(out, cube(0, 0, 15), 3, 6) + T(850, 806, s.a2, 26, C.ink, { a: 'middle' });
  // right: checked, then kept
  b += R(1200, 400, 340, 236, C.panel, { s: C.green }) + T(1226, 448, s.j[0], lang === 'en' ? 30 : 31, C.ink, { w: 700 }) + s.j[1].map((t, i) => R(1226, 470 + i * 52, 288, 42, C.mid) + T(1246, 500 + i * 52, t, 26, C.ink, { w: 600 }) + `<g transform="translate(1486 ${491 + i * 52})">${['<path d="M-9 0H9M0-9V9" stroke="#CFE8DB" stroke-width="4"/>', '<path d="M-9-4H7l-5-5M9 5H-7l5 5" stroke="#CFE8DB" stroke-width="3.4" fill="none"/>', '<path d="M-9 0H9" stroke="#CFE8DB" stroke-width="4"/>'][i]}</g>`).join('');
  const bk = `M1370 394C1350 230 1130 130 ${cx + dx / 2 + 40} 206`; b += P(bk, C.green, { w: 4, end: 'green' }) + move(bk, cube(0, 0, 13, GREEN3), 2, 6) + T(1296, 236, s.a3, 26, C.green);
  return page(1600, 834, b, lang); };
