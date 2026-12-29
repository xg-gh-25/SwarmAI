import { C, T, TT, R, P, lamp, person, cube, bee, move, dot, belt, page, GREEN3 } from './lib.mjs';
const S = { en: { t: 'The autonomous development loop', g: 'Every round of work improves the conditions for the next one.',
  s: [['Human / Owner', ['Goal, boundaries,', 'what needs approval']], ['Swarm Dispatch', ['Splits the work,', 'sends it to Hives']], ['Hive Execution', ['Builds, tests,', 'resolves Git conflicts']], ['Review & Verification', ['Host reviews changes,', 'runs quality checks']], ['Land & Learn', ['Merges the code,', 'feeds the Brain']]], brain: 'Brain', l: 'into the next round', r: 'what was learned' },
 zh: { t: 'SwarmAI 的自主开发循环', g: '目标：每一轮工作都改善下一轮工作的条件',
  s: [['Human / Owner', ['设定目标、边界', '和审批']], ['Swarm Dispatch', ['拆分任务，派给', '不同 Hive']], ['Hive Execution', ['独立开发、测试，', '解决 Git 冲突']], ['Review & Verification', ['主机审查返回修改，', '执行质量检查']], ['Land & Learn', ['合入代码，把经验', '反馈给 Brain']]], brain: 'Brain', l: '进入下一轮', r: '学到的经验' } };
export default (lang) => { const s = S[lang]; let b = T(60, 80, s.t, 46, C.ink, { w: 600 }) + T(60, 122, s.g, 27, C.gold, { w: 500 });
  const w = 284, gap = 15, y = 392, X = (i) => 60 + i * (w + gap), M = (i) => X(i) + w / 2;
  b += belt(60, 1540, 372); b += move('M70 355H1530', cube(0, 0, 17), 5, 15);
  // stations
  b += lamp(M(0), 196, 92, 356, { rope: 150 }) + person(M(0), 352, 1.15);
  const box = (x, y, c = '#454B54') => `<rect x="${x}" y="${y}" width="70" height="44" rx="4" fill="${c}"/><circle cx="${x + 18}" cy="${y + 22}" r="4" fill="${C.green}"/><path d="M${x + 32} ${y + 22}h26" stroke="#8B919A" stroke-width="4" stroke-linecap="round"/>`;
  const gate = (x, hot) => `<path d="M${x - 58} 372V232H${x + 58}V372H${x + 36}V256H${x - 36}V372Z" fill="${hot || '#3A4048'}" stroke="#6B727B" stroke-width="2"/>`;
  b += gate(M(1)); [[-78, 196], [8, 196]].forEach(([d]) => 0); const fan = [-70, 0, 70].map((d) => `M${M(1)} 232C${M(1)} 200 ${M(1) + d} 214 ${M(1) + d} 186`); fan.forEach((p, i) => { b += P(p, '#5A606A', { w: 2.5 }) + move(p, bee(1), 1, 6, { ph: i / 3 }); });
  b += [-80, 0, 80].map((d, i) => box(M(2) - 35 + d, 190 + (i % 2 ? 0 : 0))).join('') + [-80, 0, 80].map((d) => P(`M${M(2) + d} 234V258`, '#5A606A', { w: 2.5 })).join('') + gate(M(2)).replace('V232H', 'V258H').replace('V256H', 'V282H');
  b += gate(M(3)) + `<circle cx="${M(3)}" cy="204" r="25" fill="none" stroke="${C.ink}" stroke-width="6"/><path d="M${M(3) + 18} 222l20 20" stroke="${C.ink}" stroke-width="8" stroke-linecap="round"/><path d="M${M(3) - 11} 204l8 9 15-17" stroke="${C.green}" stroke-width="5" fill="none" stroke-linecap="round" stroke-linejoin="round"/>`;
  b += gate(M(4), '#2A5140') + `<path d="M${M(4) - 22} 206l15 16 30-34" stroke="${C.green}" stroke-width="8" fill="none" stroke-linecap="round" stroke-linejoin="round"/>`;
  s.s.forEach(([n, d], i) => { const f = i === 0 ? C.gold : i === 4 ? C.mid : '#24282D', ink = i === 0 ? '#16181B' : C.ink; b += R(X(i), 410, w, 152, f) + `<circle cx="${X(i) + 34}" cy="446" r="17" fill="${i === 0 ? '#16181B' : C.gold}"/>` + T(X(i) + 34, 455, i + 1, 24, i === 0 ? C.gold : '#16181B', { a: 'middle', w: 700 }) + T(X(i) + 60, 455, n, n.length > 18 ? 21.5 : 27, ink, { w: 700 }) + TT(X(i) + 20, 502, d, 25, i === 0 ? '#3b3220' : i === 4 ? '#D3E6DB' : C.dim, { lh: 35 }); });
  const bk = `M${M(4)} 570V648Q${M(4)} 672 ${M(4) - 24} 672H934`, bk2 = `M666 672H${M(0) + 24}Q${M(0)} 672 ${M(0)} 648V578`; b += P(bk, C.green, { w: 4, end: 'green' }) + P(bk2, C.green, { w: 4, end: 'green' }) + move(bk, cube(0, 0, 12, GREEN3), 2, 6) + move(bk2, cube(0, 0, 12, GREEN3), 2, 6);
  b += R(674, 632, 252, 80, C.deep, { s: C.green, r: 40 }) + T(800, 685, s.brain, 36, C.ink, { a: 'middle', w: 700 }) + T(1130, 654, s.r, 26, C.green, { a: 'middle' }) + T(440, 654, s.l, 26, C.green, { a: 'middle' });
  return page(1600, 742, b, lang); };
