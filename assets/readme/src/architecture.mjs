import { C, T, TT, R, P, H, lamp, person, cube, bee, move, dot, page, GREEN3 } from './lib.mjs';
const S = { en: { t: 'Architecture', g: 'The model proposes. The system around it decides.', l: [
  ['You', 'what you see', ['Chats + Canvas', 'Needs You', 'Outputs', 'Brain page', 'Swarm Out', 'Bots']], ['Many hands', 'who does the work', ['Native agent', 'Pipeline', 'Hives', 'Reviewers', 'Bots', 'Pollinate']],
  ['One Brain', 'what it knows', ['Context, Memory', 'Domain Brains', 'General Brain', 'Code graph', 'CDF: writes', 'Recall: reads']], ['Harness', 'what holds it together', ['Sessions', 'Hooks', 'Safety gates', 'Jobs', 'Ship loop', 'Eval']],
  ['Runs on', 'your own machines', ['macOS', 'Windows', 'Linux', 'Your SSH machine', 'Elastic Workers', 'EC2']]], m: 'Claude on Amazon Bedrock, through the Claude Agent SDK', up: 'lessons', dn: 'knowledge' },
 zh: { t: '架构', g: '模型提议，外面这套系统来定', l: [
  ['你', '看得见的地方', ['Chats + Canvas', 'Needs You', 'Outputs', 'Brain 页面', 'Swarm Out', 'Bots']], ['多双手', '谁来干活', ['原生 Agent', 'Pipeline', 'Hives', '审查专家', 'Bots', 'Pollinate']],
  ['一个大脑', '它知道什么', ['Context、记忆', '领域 Brain', 'General Brain', '代码图谱', 'CDF：写', 'Recall：读']], ['Harness', '靠什么撑住', ['会话', 'Hooks', '安全关卡', '定时任务', 'Ship 循环', 'Eval']],
  ['运行在', '你的机器、你的账号', ['macOS', 'Windows', 'Linux', '你的 SSH 机器', 'Elastic Workers', 'EC2']]], m: 'Amazon Bedrock 上的 Claude，经由 Claude Agent SDK', up: '经验', dn: '知识' } };
export default (lang) => { const s = S[lang]; let b = T(60, 80, s.t, 46, C.ink, { w: 600 }) + T(60, 122, s.g, 27, C.dim); const y0 = 160, h = 108, st = 122;
  const st3 = [[C.gold, null, '#16181B', '#5B4A22', '#FBE6B8', '#16181B'], ['#2B3036', '#5A606A', C.ink, C.dim, '#3F464E', C.ink], [C.deep, C.green, C.ink, '#9DC7B0', C.mid, C.ink], ['#17191C', '#4A4F57', C.ink, C.dim, '#24282D', C.ink], ['#101215', C.line, C.dim, C.low, '#1A1D21', C.dim]];
  s.l.forEach(([n, d, c], i) => { const y = y0 + i * st, k = st3[i]; b += R(60, y, 1400, h, k[0], { s: k[1] }) + T(88, y + 50, n, 33, k[2], { w: 700 }) + T(88, y + 82, d, d.length > 24 ? 18.5 : 22, k[3]) + c.map((t, j) => R(354 + j * 182, y + 26, 172, 56, k[4]) + T(440 + j * 182, y + 62, t, t.length > 14 ? 20 : 22.5, k[5], { a: 'middle', w: 600 })).join(''); });
  const x = 1506, a = y0 + st + h / 2, z = y0 + 2 * st + h / 2, up = `M1466 ${z + 14}H${x - 18}V${a + 14}H1470`, d1 = `M1466 ${a - 16}H${x + 8}V${z + 38}H1470`; b += P(up, C.green, { w: 4, end: 'green' }) + move(up, dot('#CFE8DB', 6), 2, 4) + P(d1, '#CFD3D8', { w: 3.5, end: 'white' }) + move(d1, cube(0, 0, 10), 2, 4);
  b += T(x - 26, z + 74, '', 20); b += `<g transform="translate(1545 ${(a + z) / 2}) rotate(90)">` + T(0, 0, lang === 'en' ? 'knowledge out, lessons back' : '知识出去，经验回来', 23, C.green, { a: 'middle' }) + '</g>';
  const y = y0 + 5 * st; b += R(60, y, 1400, 58, 'none', { s: '#4A4F57', d: '7 7' }) + T(760, y + 38, s.m, 26, C.dim, { a: 'middle' });
  return page(1600, y + 90, b, lang); };
