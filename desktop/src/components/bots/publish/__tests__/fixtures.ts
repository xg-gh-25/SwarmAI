/** Made-up answers of the publishing service for one made-up person (a balcony gardener), in
 *  every state the page has. Dates count from now, so "today" and "day 3" stay what they say. */
import type { Finding, Note, NoteRead, NoteRow, SocialComment, SocialPage, SocialRun, SocialSettings, SocialWindow, Topic, WindowStep } from '../../../../services/social';

const DAY = 86_400_000;
export const ago = (days: number, minutes = 0) => new Date(Date.now() - days * DAY - minutes * 60_000).toISOString();
/** Earlier today, whatever the hour the test runs at. */
export const earlier = () => new Date(Math.max(new Date().setHours(0, 0, 1, 0), Date.now() - 40 * 60_000)).toISOString();

export type Lang = 'zh' | 'en';
const of = (lang: Lang) => (zh: string, en: string) => (lang === 'zh' ? zh : en);

export const settings = (lang: Lang = 'en', over: Partial<SocialSettings> = {}): SocialSettings => {
  const s = of(lang);
  return {
    lines: [{ id: 'veg', name: s('阳台种菜', 'Balcony vegetables'), about: s('一平米能种出什么，种不出什么', 'What a square metre can grow, and what it cannot') },
      { id: 'soil', name: s('土和肥', 'Soil and feed'), about: s('为什么同样的盆，别人的长得好', 'Why the same pot does better at the neighbour\'s') },
      { id: 'year', name: s('四季安排', 'The year'), about: s('每个月做什么', 'What to do in each month') }],
    voice: s('平实，不夸张，说清楚失败的地方', 'Plain, no exaggeration, honest about what failed'), reader: s('第一次在阳台种菜的人', 'People who grow vegetables on a balcony for the first time'),
    sources: [{ id: 's1', path: '/home/me/garden-notes', pattern: '*.md' }], use_signals: true, banned: [s('绝对', 'miracle')],
    min_score: 8, at: '12:00', enabled: true, notify: true, language: lang, account: '', ...over };
};

const read = (at: string, day: number, over: Partial<NoteRead> = {}): NoteRead => ({ at, day, how: 'page', shown: null, cover_rate: null, views: 640, likes: 31, collects: 58, comments: 6, shares: null, follows: 9, ...over });

export function note(id: string, over: Partial<NoteRow> = {}, lang: Lang = 'en'): NoteRow {
  const s = of(lang);
  return {
    id, state: 'ready', kind: 'pages', line: 'soil', topic_id: 'topic-9', title: s('盆里的土，一年要换几次', 'How often to change the soil in a pot'),
    tags: lang === 'zh' ? ['阳台种菜', '种菜新手', '土壤', '家庭园艺'] : ['balcony', 'gardening', 'soil', 'beginners'], pages: 6, film_s: null,
    sources: [{ ref: 's1:soil/2025-log.md', title: s('2025 年换土记录', 'Soil log 2025') }, { ref: 's1:soil/tests.md', title: s('三种土的对比', 'Three soils compared') }],
    score: 8, review: { reason: '', changes: [
      { what: s('去掉「所有植物都适用」', 'Took out "works for every plant"'), why: s('材料里只试过番茄和辣椒', 'The notes only cover tomatoes and peppers') },
      { what: s('把「翻倍」改成「从 9 颗到 14 颗」', 'Changed "twice as many" to "from 9 to 14"'), why: s('原文是这两个数', 'These are the numbers in the source') }] },
    form: { cover: 'big', title: 'question' }, problems: [], made_at: earlier(), published_at: null, published_by: null,
    judgment: null, edited_at: null, last_read: null, media: `key-of-${id}`, ...over };
}
export const BODY = {
  zh: '不用每年全换。我记了一年，换掉三分之一就够了。\n\n第一盆整盆换新土，第二盆只换上面三分之一，第三盆不动。到八月，第一盆结了 14 颗番茄，第二盆 13 颗，第三盆 9 颗。\n\n差别不在土有多新，在水能不能下得去。用了一年的土会板结，浇下去的水从盆边流走，根喝不到。\n\n所以我现在的做法是：春天挖掉上面三分之一，剩下的捏碎，掺一把粗砂，再补新土。\n\n只试过番茄和辣椒，叶菜可能不一样。\n\n你家的盆，浇水以后多久才从底下流出来？',
  en: 'Not all of it, every year. I kept notes for a year, and a third is enough.\n\nThe first pot got new soil, the second only its top third, the third nothing. By August the first had 14 tomatoes, the second 13, the third 9.\n\nIt is not how new the soil is but whether water gets through. After a year soil packs down, the water runs off along the wall of the pot, and the roots stay dry.\n\nSo in spring I now take out the top third, crumble the rest, mix in a handful of coarse sand and fill up with new soil.\n\nI only tried tomatoes and peppers. Leafy greens may differ.\n\nHow long does it take until water comes out at the bottom of your pot?' };
export const whole = (row: NoteRow, over: Partial<Note> = {}, lang: Lang = 'en'): Note => {
  const { last_read, ...rest } = row;
  return { ...rest, body: BODY[lang], reads: last_read ? [last_read] : [], comments: [], ...over };
};

export const topic = (id: string, over: Partial<Topic> = {}): Topic => ({ id, line: 'veg', title: `Topic ${id}`, claim: `Claim of ${id}`, sources: [`s1:${id}.md`], from: 'sources', comment_ids: [], state: 'open', created_at: ago(4), ...over });
export const comment = (id: string, over: Partial<SocialComment> = {}): SocialComment => ({ id, note_id: 'pub-1', text: `Comment ${id}`, at: ago(1), kind: 'question', same_as: null, state: 'open', draft: `Reply to ${id}`, how: 'page', ...over });
export const finding = (id: string, over: Partial<Finding> = {}): Finding => ({ id, about: 'line', comment_ids: [], code: 'better', params: { group: 'soil', metric: 'collects', rate: 11, rest: 6, n: 5, n_rest: 7 }, text: '',
  evidence: [{ note_id: 'pub-1', value: 12 }, { note_id: 'pub-2', value: 10 }], state: 'applied', made_at: ago(2), decided_at: null, ...over });
export const run = (over: Partial<SocialRun> = {}): SocialRun => ({ id: 'run-1', by: 'timer', topic_id: null, step: 'done', started_at: earlier(), ended_at: earlier(), result: 'ready', reason: null, note_ids: [], ...over });
const STEPS: WindowStep['id'][] = ['sign_in', 'choose', 'upload', 'fill', 'publish'];
export const window_ = (now: WindowStep['id'] | null, over: Partial<SocialWindow> = {}): SocialWindow => ({ open: !!now, for: 'upload', note_id: 'n-1', filled: now === 'publish', last_read_at: null, error: null,
  steps: STEPS.map((id, i) => ({ id, state: !now || i > STEPS.indexOf(now) ? 'todo' : i === STEPS.indexOf(now) ? 'now' : 'done' })), ...over });

export const page = (over: Partial<SocialPage> = {}, lang: Lang = 'en'): SocialPage => ({
  set_up: true, here: true, platform: { id: 'xiaohongshu', limits: { title_min: 6, title_max: lang === 'zh' ? 20 : 60, body_min: 60, body_max: 1000, tags_max: 10, page_max: 18 } },
  settings: settings(lang), run: null, window: null, notes: [], topics: [], comments: [], findings: [],
  totals: { days: 30, notes: 0, views: null, likes: null, collects: null, comments: null, follows: null }, ...over });

/** Two weeks in: posts with numbers, topics, comments, findings. */
export function full(over: Partial<SocialPage> = {}, lang: Lang = 'en'): SocialPage {
  const s = of(lang);
  const out = (id: string, days: number, zh: string, en: string, r: Partial<NoteRead> | null, more: Partial<NoteRow> = {}) =>
    note(id, { state: 'published', title: s(zh, en), made_at: ago(days, 90), published_at: ago(days), published_by: 'seen', last_read: r && read(ago(1), Math.max(1, days - 1), r), ...more }, lang);
  const pub = [
    out('pub-0', 1, '冬天的阳台，还能种什么', 'What still grows on a balcony in winter', null, { line: 'year', kind: 'film', pages: null, film_s: 74 }),
    out('pub-1', 4, '浇水浇不死，是盆底的错', 'Overwatering is the pot\'s fault', { views: 2140, likes: 96, collects: 257, comments: 18, follows: 21 }, { last_read: readsOfPub1[2], judgment: s('收藏多、评论也多，读者把它当成对照表用。标题点出了一个大家以为是自己错的问题。', 'Many saves and many comments: readers keep it as a checklist. The title names a problem everyone thought was their own mistake.') }),
    out('pub-2', 6, '三种土，我各种了一盆番茄', 'Three soils, one tomato plant each', { views: 1320, likes: 54, collects: 132, comments: 9, follows: 8 }, { form: { cover: 'compare', title: 'contrast' } }),
    out('pub-3', 8, '一平米阳台，一年能收多少菜', 'What one square metre yields in a year', { views: 870, likes: 40, collects: 47, comments: 4, follows: null }, { line: 'veg', kind: 'film', pages: null, film_s: 76, form: { cover: 'film', title: 'question' } }),
    out('pub-4', 11, '薄荷为什么不能和别的种一起', 'Why mint needs a pot of its own', { views: 610, likes: 22, collects: 31, comments: 0, follows: 2 }, { line: 'veg' }),
  ];
  return page({
    notes: [note('n-1', {}, lang), ...pub,
      note('rej-1', { state: 'rejected', made_at: ago(2), title: s('咖啡渣当肥料，一定要先发酵', 'Coffee grounds must be composted first'), score: 6, review: { changes: [], reason: s('只有一次试验，撑不起「一定」。', 'One trial does not carry a "must".') } }, lang),
      note('drop-1', { state: 'dropped', made_at: ago(5), title: s('我的工具清单', 'My tools') }, lang)],
    topics: [
      topic('topic-1', { state: 'next', line: 'veg', title: s('小番茄打不打顶，差多少', 'Pinching out cherry tomatoes: how much it changes'), claim: s('打顶让果子早两周红，但总数会少三成。值不值，看你有多少盆。', 'Pinched plants ripen two weeks earlier but bear a third less. Whether that pays depends on how many pots you have.'), sources: ['s1:tomato/2025.md', 'signal:https://example.org/study'] }),
      topic('topic-2', { line: 'soil', title: s('为什么新买的营养土反而长不好', 'Why new potting soil can do worse'), claim: s('刚拆袋的土太松，浇水留不住。', 'Fresh from the bag it is too loose to hold water.') }),
      topic('topic-3', { line: 'year', title: s('二月只做三件事', 'Three things to do in February'), claim: s('育苗、修枝、查虫，其他都可以等。', 'Sow, prune, look for pests. The rest can wait.') }),
      topic('topic-4', { line: 'veg', from: 'comments', title: s('读者在《一平米阳台，一年能收多少菜》下的提问', 'Readers asked under “What one square metre yields in a year”'), claim: s('回答读者在《一平米阳台，一年能收多少菜》下提出的问题（评论 7f3a）。', 'Answer what readers asked under “What one square metre yields in a year” (comment 7f3a).'), question: s('朝北的阳台能种什么？', 'What can a north-facing balcony grow?'), sources: [] }),
      topic('topic-5', { state: 'dropped', line: 'veg', title: s('水培生菜', 'Lettuce in water'), claim: s('比土里快一周。', 'A week faster than in soil.') })],
    comments: [
      comment('c-1', { text: s('盆底打几个孔合适？我家的一直积水', 'How many holes should the pot have? Mine always holds water'), draft: s('直径 20 厘米的盆打 5 个左右，关键是孔别贴着底面，垫高一点水才走得掉。', 'About five for a 20 cm pot. What matters more is a gap underneath, so that the water can leave.') }),
      comment('c-2', { same_as: 'c-1', text: s('同问，几个孔？', 'Same here, how many?') }),
      comment('c-3', { kind: 'disagrees', text: s('不同意，我浇多了就是会烂根，跟盆没关系', 'I disagree. When I water too much the roots rot, whatever the pot'), draft: s('你说的情况也有，尤其是冬天。我的记录都是夏天的，冬天水干得慢，确实要少浇。', 'That happens too, above all in winter. My notes are from summer; in the cold pots dry slowly and need less.') })],
    findings: [
      finding('f-1'),
      finding('f-2', { about: 'asked', code: 'asked', comment_ids: ['c-1'], params: { question: s('盆底打几个孔合适？我家的一直积水', 'How many holes should the pot have? Mine always holds water'), n: 2 }, evidence: [{ note_id: 'pub-1', value: null }], state: 'suggested' }),
      finding('f-3', { about: 'note', code: 'next_note', params: {}, text: s('封面直接写出那个常见的误会，不要写结论。', 'Put the common mistake on the cover, not the conclusion.'), evidence: [{ note_id: 'pub-1', value: null }], state: 'suggested' }),
      finding('f-4', { about: 'cover', code: 'not_enough', params: { group: 'number', have: 1, need: 4 }, evidence: [], state: 'waiting' })],
    window: window_(null, { for: null, note_id: null, steps: [], last_read_at: ago(1) }),
    totals: { days: 30, notes: 5, views: 4940, likes: 212, collects: 467, comments: 31, follows: 31 }, ...over }, lang);
}
export const readsOfPub1: NoteRead[] = [read(ago(3), 1, { views: 210, likes: 12, collects: 19, comments: 2, follows: 1 }), read(ago(2), 2, { views: 980, likes: 47, collects: 101, comments: 8, follows: 9 }),
  read(ago(1), 3, { how: 'screenshot', shown: 17800, cover_rate: 0.12, views: 2140, likes: 96, collects: 257, comments: 18, follows: 21 })];
