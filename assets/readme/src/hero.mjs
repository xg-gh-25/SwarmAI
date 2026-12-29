import fs from 'node:fs'; import { C, T, TT, R, P, H, lamp, person, cube, bee, move, dot, page, GREEN3 } from './lib.mjs';
const icon = 'data:image/png;base64,' + fs.readFileSync(new URL('./icon.png', import.meta.url)).toString('base64');
const S = { en: { tag: 'One brain, many hands. You decide, it delivers.', you: 'You', y3: ['Goal', 'Boundaries', 'Judgment'], brain: 'One Brain', cells: [['Domain', 'Brains'], ['Memory'], ['Rules'], ['Lessons'], ['Library'], ['Code', 'graph']], hands: 'Many hands',
  h: [['Chats', 'work beside you'], ['Swarm Out', 'tasks on your Hives'], ['Pipeline', 'intent to landed code'], ['Reviewers', 'fresh eyes, no memory'], ['Bots', 'watch what comes in'], ['Pollinate', 'decks, films, reports']],
  out: 'Delivered', o: ['Code', 'Decks', 'Films', 'Reports', 'Replies'], need: 'Needs You: only what you alone can decide', back: 'Every lesson comes home. The next task starts smarter.', har: 'Harness', hs: ['Sessions', 'Hooks', 'Safety gates', 'Jobs', 'Ship loop', 'Eval'] },
 zh: { tag: '一个大脑，多双手。你来定，它交付。', you: '你', y3: ['目标', '边界', '判断'], brain: '一个大脑', cells: [['领域', 'Brain'], ['记忆'], ['规则'], ['经验'], ['Library'], ['代码图谱']], hands: '多双手',
  h: [['Chats', '在你身边干活'], ['Swarm Out', '任务派到你的 Hive'], ['Pipeline', '从意图到合入的代码'], ['审查专家', '新眼睛，不带记忆'], ['Bots', '盯着进来的消息'], ['Pollinate', 'Deck、影片、报告']],
  out: '交付', o: ['代码', 'Deck', '影片', '报告', '回复'], need: 'Needs You：只有你能定的事才找你', back: '每条经验都回家，下一个任务起点更高', har: 'Harness', hs: ['会话', 'Hooks', '安全关卡', '定时任务', 'Ship 循环', 'Eval'] } };
export default (lang) => { const s = S[lang], L = 6; let b = '';
  // faint comb behind everything
  for (let r = 0; r < 12; r++) for (let q = 0; q < 22; q++) { const x = 40 + q * 80 + (r % 2) * 40, y = 20 + r * 69.5, d = Math.hypot(x - 720, y - 450); if (d < 640) b += H(x, y, 44, 'none', C.gold, { sw: 1, style: `opacity:${(.1 * (1 - d / 640)).toFixed(3)}` }); }
  b += `<image href="${icon}" x="56" y="36" width="84" height="84"/>` + T(158, 84, 'SwarmAI', 54, C.ink, { w: 700, ls: -1 }) + T(160, 118, s.tag, 26, C.dim);
  // you
  b += lamp(190, 278, 128, 556, { rope: 186, k: 1.25 }) + person(190, 548, 1.5) + T(190, 624, s.you, 44, C.gold, { a: 'middle', w: 600 }) + TT(190, 664, s.y3, 27, C.ink, { a: 'middle', lh: 37 });
  // brain
  const cx = 690, cy = 484, r = 98, g = r + 5, dx = g * Math.sqrt(3), dy = g * 1.5, pos = [[-dx / 2, -dy], [dx / 2, -dy], [dx, 0], [dx / 2, dy], [-dx / 2, dy], [-dx, 0]];
  const go = 'M326 484H506'; b += P(go, C.gold, { w: 4, end: 'gold' }) + move(go, cube(0, 0, 17), 2, 3);
  b += `<circle cx="${cx}" cy="${cy}" r="290" fill="url(#halo)" opacity=".34" class="glow"/>` + T(cx, 208, s.brain, 40, C.green, { a: 'middle', w: 600 });
  pos.forEach(([x, y], i) => { b += H(cx + x, cy + y, r, C.deep, C.green, { style: `--a:${C.deep};--b:#3E7A60;animation:lit ${L}s ease-in-out infinite;animation-delay:${(i - 6) * L / 6}s` }); const c = s.cells[i], sz = 29; b += TT(cx + x, cy + y + (c.length > 1 ? -5 : 10), c, sz, C.ink, { a: 'middle', w: 600, lh: 35 }); });
  b += H(cx, cy, r, '#2A2110', C.gold, { sw: 4 }) + `<image href="${icon}" x="${cx - 62}" y="${cy - 62}" width="124" height="124"/>`;
  // hands
  const hx = 1052, hw = 316, hh = 74, y0 = 234, st = 86; b += T(hx, 208, s.hands, 40, C.ink, { w: 600 });
  s.h.forEach(([n, d], i) => { const y = y0 + i * st, my = y + hh / 2, p = `M${cx + dx + r * .87 + 4} ${cy}C${hx - 60} ${cy} ${hx - 90} ${my} ${hx - 6} ${my}`; b += P(p, '#5A606A', { w: 2.5 }) + R(hx, y, hw, hh, '#24282D', { s: '#4A4F57' }) + `<rect x="${hx}" y="${y}" width="7" height="${hh}" fill="${C.gold}" opacity=".9"/>` + T(hx + 26, y + 33, n, 28, C.ink, { w: 700 }) + T(hx + 26, y + 61, d, 22, C.dim);
    b += move(p, bee(1.25), 1, L, { ph: (i * 5 % 6) / 6 }); const q = `M${hx + hw + 4} ${my}H1410`; b += P(q, '#5A606A', { w: 2.5 }) + move(q, cube(0, 0, 11), 1, L / 2, { ph: (i * 2 % 6) / 6 }); });
  const ob = y0 + 5 * st + hh; b += R(1414, y0, 142, ob - y0, C.ink) + T(1485, 208, s.out, lang === 'en' ? 34 : 40, C.ink, { a: 'middle', w: 600 }) + s.o.map((t, i) => cube(1485, y0 + 40 + i * 98, 17, ['#FBE6B8', '#E9C57C', '#C29A52']) + T(1485, y0 + 86 + i * 98, t, 27, '#16181B', { a: 'middle', w: 600 })).join('');
  // only what a person must decide goes up and back
  b += P('M1330 230V142H222Q190 142 190 214', C.gold, { w: 3, d: '3 11', end: 'gold' }) + move('M1330 230V142H222Q190 142 190 214', dot('#FFF1CC', 7), 1, L); const nw = lang === 'en' ? 540 : 450; b += R(1290 - nw, 120, nw, 44, C.bg) + T(1290 - nw / 2, 151, s.need, 27, C.gold, { a: 'middle', w: 600 });
  // lessons come home
  const bk = `M1485 ${ob + 6}V780Q1485 804 1460 804H${cx + 30}Q${cx} 804 ${cx} 774V${cy + dy + r * .5 + 60}`; b += P(bk, C.green, { w: 4, end: 'green' }) + move(bk, cube(0, 0, 13, GREEN3), 4, L); const bw = lang === 'en' ? 690 : 540; b += R(1100 - bw / 2, 782, bw, 44, C.bg) + T(1100, 813, s.back, 26, C.green, { a: 'middle', w: 600 });
  // harness
  b += R(56, 852, 1500, 62, '#15171A', { s: C.line }) + T(84, 893, s.har, 28, C.ink, { w: 700 }) + s.hs.map((t, i) => T(300 + i * 208, 893, t, 26, C.dim) + (i < 6 ? `<circle cx="${278 + i * 208}" cy="884" r="4" fill="${C.low}"/>` : '')).join('');
  return page(1600, 946, b, lang); };
