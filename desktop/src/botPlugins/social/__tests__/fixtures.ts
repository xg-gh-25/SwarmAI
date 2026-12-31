/** Made-up answers of `/api/social` for one made-up person (a balcony gardener), in the shapes of
 *  docs/design/2026-12-31-social-bot.md. Dates count from now, so "today" stays what it says. */
import type { Block, Channel, ChannelPage, ChannelSettings, Comment, Finding, NoteRead, Post, PostRow, Run, Shared, SocialBot, SocialWindow, Topic, WindowStep } from '../routes';

const DAY = 86_400_000;
// one moment for all of a file's data: two posts of the same day are of the same time, whichever is made first
const NOW = Date.now();
export const ago = (days: number, minutes = 0) => new Date(NOW - days * DAY - minutes * 60_000).toISOString();
/** Earlier today, whatever the hour the test runs at. */
export const earlier = () => new Date(Math.max(new Date().setHours(0, 0, 1, 0), Date.now() - 40 * 60_000)).toISOString();

export type Lang = 'zh' | 'en';
const of = (lang: Lang) => (zh: string, en: string) => (lang === 'zh' ? zh : en);
const WEEK = [0, 1, 2, 3, 4, 5, 6];

export const shared = (lang: Lang = 'en', over: Partial<Shared> = {}): Shared => {
  const s = of(lang);
  return {
    lines: [{ id: 'veg', name: s('阳台种菜', 'Balcony vegetables'), about: s('一平米能种出什么，种不出什么', 'What a square metre can grow, and what it cannot') },
      { id: 'soil', name: s('土和肥', 'Soil and feed'), about: s('为什么同样的盆，别人的长得好', 'Why the same pot does better at the neighbour\'s') },
      { id: 'year', name: s('四季安排', 'The year'), about: s('每个月做什么', 'What to do in each month') }],
    sources: [{ id: 's1', path: '/home/me/garden-notes', pattern: '*.md' }], use_signals: true, banned: [s('绝对', 'miracle')], min_score: 8, at: '12:00', enabled: true, notify: true,
    language: lang, stance: s('没试过的，就说没试过', 'What was not tried is said to be not tried'), links: ['https://garden.example/log'], ...over };
};
export const own = (over: Partial<ChannelSettings> = {}): ChannelSettings => ({ on: true, days: WEEK, reader: '', voice: '', language: 'en', account: 'Balcony Log', window: false, ...over });
const rule = (value: number, stops = true) => ({ value, stops, source: 'https://rules.example/limits', checked: '2026-12-31' });
/** Pictures with a text, by hand. */
export const pictures = (over: Partial<Channel> = {}): Channel => ({
  id: 'xiaohongshu', names: { en: 'Xiaohongshu', zh: '小红书' }, kinds: ['pages', 'film'], way: 'by_hand', ways: ['by_hand', 'window'],
  limits: { title_max: rule(20), body_max: rule(1000), page_max: rule(18) }, count: 'each', language: 'zh', links: 'none',
  ai_label: { must: true, say: { en: 'On the publish page, choose 「笔记含AI合成内容」.', zh: '在发布页选「笔记含AI合成内容」。' }, source: 'https://rules.example/ai', checked: '2026-12-31' },
  red_lines: [{ text: { en: 'An account whose posts are all published by AI is closed.', zh: '主页内容全部由 AI 托管代发的账号会被封禁。' }, source: 'https://rules.example/ai-hosting', checked: '2026-12-31' },
    { text: { en: 'No links and no contact details in the text.', zh: '正文里不能有链接和联系方式。' }, source: 'https://rules.example/links', checked: '2026-12-29' }],
  numbers: ['shown', 'cover_rate', 'views', 'likes', 'collects', 'comments', 'shares', 'follows'], due: true,
  checked: '2026-12-29', set_up: true, settings: own({ language: 'zh', reader: 'People who grow vegetables on a balcony for the first time' }), window_state: null, ...over });
/** Short texts, through the platform's own window. */
export const texts = (over: Partial<Channel> = {}): Channel => ({
  id: 'x', names: { en: 'X', zh: 'X' }, kinds: ['posts'], way: 'intent', ways: ['intent', 'by_hand'], limits: { text_max: rule(280) }, count: 'x', language: 'en', links: 'own',
  ai_label: null, red_lines: [{ text: { en: 'No program may operate the website; an account that does is suspended.', zh: '不能用程序操作网页，违反会被封号。' }, source: 'https://rules.example/automation', checked: '2026-12-31' }],
  numbers: ['shown', 'likes', 'collects', 'comments', 'shares'], due: true,
  checked: '2026-12-31', set_up: true, settings: own({ days: [0, 2, 4] }), window_state: null, ...over });

export const blocks = (lang: Lang = 'en'): Block[] => {
  const s = of(lang);
  return [
    { id: 'b1', kind: 'number', text: s('到八月，三盆番茄分别结了 14、13、9 颗', 'By August the three pots had 14, 13 and 9 tomatoes'), holds_when: s('番茄，朝南阳台', 'tomatoes on a south balcony'), from: 's1:soil/2025-log.md', own: true },
    { id: 'b2', kind: 'story', text: s('第三盆的土没换，水从盆边流走，根是干的', 'The third pot kept its old soil; the water ran off along the wall and the roots stayed dry'), holds_when: '', from: 'answer:q1', own: true },
    { id: 'b3', kind: 'fact', text: s('用了一年的土会板结', 'After a year potting soil packs down'), holds_when: '', from: 'signal:https://soil.example/study', own: false },
    { id: 'b4', kind: 'limit', text: s('只试过番茄和辣椒，叶菜没试过', 'Only tomatoes and peppers were tried, no leafy greens'), holds_when: '', from: 's1:soil/tests.md', own: false }];
};
export const topic = (id: string, over: Partial<Topic> = {}): Topic => ({ id, line: 'veg', title: `Topic ${id}`, claim: `Claim of ${id}`, sources: [`s1:${id}.md`], from: 'sources', comment_ids: [], created_at: ago(4),
  next: false, out: false, not_before: null, channels: null, core: null, questions: [], at: {}, waits: false, ...over });
export const THREAD = {
  en: ['I grew the same tomato in three pots for a year.\n\nNew soil: 14 tomatoes.\nA third new: 13.\nOld soil: 9.\n\nYou do not have to change it all.', 'It is not how new the soil is.\n\nAfter a year it packs down. Water runs along the wall of the pot and out at the bottom. The roots stay dry.', 'What I do now in spring:\n\n1. Take out the top third\n2. Crumble the rest\n3. A handful of coarse sand\n4. Fill up with new soil\n\nTomatoes and peppers only. How do your pots drain?'],
  zh: ['同样的番茄，我用三个盆种了一年。\n\n全换新土：14 颗\n只换三分之一：13 颗\n不换：9 颗\n\n不用每年全换。', '差别不在土有多新。\n\n用了一年的土会板结，水从盆边流走，根喝不到。', '我现在春天这样做：\n\n1. 挖掉上面三分之一\n2. 剩下的捏碎\n3. 掺一把粗砂\n4. 补上新土\n\n只试过番茄和辣椒。你家的盆排水怎么样？'] };

const BODY = {
  zh: '不用每年全换。我记了一年，换掉三分之一就够了。\n\n第一盆整盆换新土，第二盆只换上面三分之一，第三盆不动。到八月，第一盆结了 14 颗番茄，第二盆 13 颗，第三盆 9 颗。\n\n差别不在土有多新，在水能不能下得去。用了一年的土会板结，浇下去的水从盆边流走，根喝不到。\n\n所以我现在的做法是：春天挖掉上面三分之一，剩下的捏碎，掺一把粗砂，再补新土。\n\n只试过番茄和辣椒，叶菜可能不一样。\n\n你家的盆，浇水以后多久才从底下流出来？',
  en: 'Not all of it, every year. I kept notes for a year, and a third is enough.\n\nThe first pot got new soil, the second only its top third, the third nothing. By August the first had 14 tomatoes, the second 13, the third 9.\n\nIt is not how new the soil is but whether water gets through. After a year soil packs down, the water runs off along the wall of the pot, and the roots stay dry.\n\nSo in spring I now take out the top third, crumble the rest, mix in a handful of coarse sand and fill up with new soil.\n\nI only tried tomatoes and peppers. Leafy greens may differ.\n\nHow long does it take until water comes out at the bottom of your pot?' };

/** A post as the page's list has it, on pictures. */
export const post = (id: string, over: Partial<PostRow> = {}, lang: Lang = 'en'): PostRow => {
  const s = of(lang);
  return {
    id, state: 'ready', kind: 'pages', line: 'soil', topic_id: 'soil', title: s('盆里的土，不用年年全换', 'A third is enough'),
    tags: lang === 'zh' ? ['阳台种菜', '种菜新手', '土壤', '家庭园艺'] : ['balcony', 'gardening', 'soil', 'beginners'], pages: 6, film_s: null,
    sources: [{ ref: 's1:soil/2025-log.md', title: s('2025 年换土记录', 'Soil log 2025') }], score: 8, review: { reason: '', changes: [
      { what: s('去掉「所有植物都适用」', 'Took out "works for every plant"'), why: s('材料里只试过番茄和辣椒', 'Only tomatoes and peppers were tried') }] },
    problems: [], made_at: earlier(), published_at: null, published_by: null, judgment: null, edited_at: null, last_read: null, media: `key-of-${id}`,
    channel: 'xiaohongshu', core_version: 1, blocks: blocks(lang), template: 'one-claim', angle: '', remark: null, alike: null, sent: [], stale: false,
    addresses: { publish: 'https://platform.example/publish', home: 'https://platform.example/home' }, ...over };
};
/** The addresses of the platform's own window, as the backend gives them: none for a text that is out, or whose
 *  predecessor has no link. */
export const windows = (n: number, sent: PostRow['sent'] = []): PostRow['addresses'] => ({ publish: 'https://platform.example/publish', home: 'https://platform.example/home',
  intent: Array.from({ length: n }, (_, i) => (sent.some((s) => s.n === i) || (i > 0 && !sent.find((s) => s.n === i - 1)?.url) ? null : `https://platform.example/window?text=${i + 1}`)) });
export const thread = (id: string, over: Partial<PostRow> = {}, lang: Lang = 'en'): PostRow => post(id, { channel: 'x', kind: 'posts', pages: null, posts: THREAD[lang], tags: [], sources: [],
  addresses: windows(3, over.sent), ...over } as Partial<PostRow>, lang);
export const whole = (row: PostRow, over: Partial<Post> = {}, lang: Lang = 'en'): Post => {
  const { last_read, ...rest } = row;
  return { ...rest, body: row.kind === 'posts' ? '' : BODY[lang], reads: last_read ? [last_read] : [], comments: [], ...over };
};
const read = (days: number, over: Partial<NoteRead>): NoteRead => ({ at: ago(1), day: days, how: 'screenshot', shown: null, cover_rate: null, views: null, likes: null, collects: null, comments: null, shares: null, follows: null, ...over });
export const run = (over: Partial<Run> = {}): Run => ({ id: 'run-1', by: 'timer', topic_id: 'soil', step: 'done', channels: {}, started_at: earlier(), ended_at: earlier(), result: 'made', reason: null, ...over });
export const question = (id: string, text: string, why: string, answer: string | null = null) => ({ id, text, why, answer });
export const comment = (id: string, over: Partial<Comment> = {}): Comment => ({ id, note_id: 'pub-1', text: `Comment ${id}`, at: ago(1), kind: 'question', same_as: null, state: 'open', how: 'screenshot', points: [], ...over });

/** `due` as the backend says it (service.overview): on, one of its days, fewer than three waiting, none made or out today. */
const today_ = (at: string | null) => !!at && new Date(at).toDateString() === new Date().toDateString();
const due = (c: Channel, posts: PostRow[]) => { const mine = posts.filter((p) => p.channel === c.id && p.state !== 'rejected');
  return !!c.settings?.on && c.settings.days.includes((new Date().getDay() + 6) % 7) && mine.filter((p) => p.state === 'ready').length < 3 && !mine.some((p) => today_(p.made_at) || today_(p.published_at)); };
export const bot = (over: Partial<SocialBot> = {}, lang: Lang = 'en'): SocialBot => {
  const b: SocialBot = { set_up: true, here: true, settings: shared(lang), moved: null, channels: [pictures(), texts()], run: null, topics: [], posts: [], questions_open: 0, can_notify: true, set_aside: [], ...over };
  return { ...b, channels: b.channels.map((c) => ({ ...c, due: due(c, b.posts) })) };
};
export const channelPage = (over: Partial<ChannelPage> = {}): ChannelPage => ({ notes: [], comments: [], findings: [], totals: { days: 30, notes: 0, views: null, likes: null, collects: null, comments: null, follows: null }, window_state: null, ...over });
export const finding = (id: string, over: Partial<Finding> = {}): Finding => ({ id, about: 'note', code: 'next_note', comment_ids: [], params: {}, text: 'Put the common mistake on the cover, not the conclusion.',
  state: 'suggested', evidence: [{ note_id: 'pub-1', value: null }], made_at: ago(2), decided_at: null, ...over });
const STEPS: WindowStep['id'][] = ['sign_in', 'choose', 'upload', 'fill', 'publish'];
export const window_ = (now: WindowStep['id'] | null, over: Partial<SocialWindow> = {}): SocialWindow => ({ open: !!now, for: 'upload', note_id: 'n-1', filled: now === 'publish', last_read_at: null, error: null,
  steps: STEPS.map((id, i) => ({ id, state: !now || i > STEPS.indexOf(now) ? 'todo' : i === STEPS.indexOf(now) ? 'now' : 'done' })), ...over });

export const soil = (lang: Lang = 'en', over: Partial<Topic> = {}): Topic => {
  const s = of(lang);
  return topic('soil', { line: 'soil', title: s('盆里的土，一年要换几次', 'How often to change the soil in a pot'), claim: s('换掉三分之一就够了，全换没有更好', 'Changing a third is enough; changing it all is hardly better'),
    core: { version: 1, made_at: earlier(), blocks: blocks(lang) }, at: { xiaohongshu: { state: 'written', why: null, note_id: 'n-1' }, x: { state: 'written', why: null, note_id: 't-1' } }, ...over });
};
export const asking = (lang: Lang = 'en', over: Partial<Topic> = {}): Topic => {
  const s = of(lang);
  return topic('mint', { title: s('薄荷为什么要单独种', 'Why mint needs a pot of its own'), claim: s('薄荷的根会挤掉别的植物', 'Its roots push out whatever grows beside it'), waits: true, questions: [
    question('q1', s('你把薄荷和什么种在一起过？后来怎么样了？', 'What did you plant beside mint, and what became of it?'), s('没有你自己的经历，这篇就只是常识。', 'Without what you saw yourself this is only common knowledge.')),
    question('q2', s('多久以后薄荷占满了整个盆？', 'How long until the mint had the whole pot?'), s('一个具体的数字比「很快」有用。', 'A number says more than "soon".'))], ...over });
};
const TITLES: Array<[string, string]> = [['小番茄打不打顶，差多少', 'Pinching out cherry tomatoes: how much it changes'], ['为什么新买的营养土反而长不好', 'Why new potting soil can do worse'], ['二月只做三件事', 'Three things to do in February'], ['朝北的阳台能种什么', 'What a north-facing balcony can grow'],
  ['咖啡渣当肥料，先发酵再用', 'Coffee grounds need composting first'], ['一平米阳台，一年能收多少菜', 'What one square metre yields in a year'], ['浇水的时间，早上还是傍晚', 'Watering: morning or evening'], ['种子放了三年还能用吗', 'Do seeds still grow after three years'], ['盆底垫石头没有用', 'Stones at the bottom of a pot do nothing'],
  ['我为什么不再买塑料盆', 'Why I stopped buying plastic pots'], ['蚜虫来了，先别喷药', 'Aphids: do not spray first'], ['辣椒越冬，剪掉一半', 'Peppers through the winter: cut half away'], ['一张表看懂什么时候育苗', 'When to sow, in one table'], ['室内补光灯值不值', 'Is a grow light worth it'], ['香菜为什么总是不出苗', 'Why coriander does not come up'],
  ['雨水桶装在六楼', 'A rain barrel on the sixth floor'], ['自制液肥，三次失败', 'Making liquid feed: three failures'], ['阳台能不能养蚯蚓', 'Worms on a balcony']];
/** Twenty topics in the pool: one that is next, one that waits, the others in their order. */
export const twenty = (lang: Lang = 'en'): Topic[] => {
  const s = of(lang);
  const lines = ['veg', 'soil', 'year'];
  return [...TITLES.map(([zh, en], i) => topic(`t-${i}`, { title: s(zh, en), claim: s('打顶让果子早两周红，但总数会少三成。', 'It ripens two weeks earlier but bears a third less.'), line: lines[i % 3], next: i === 0, from: i === 6 ? 'person' : 'sources', sources: i === 6 ? [] : [`s1:notes/${i}.md`, ...(i % 4 ? [] : ['signal:https://example.org/study'])],
    channels: i === 4 ? ['x'] : null, at: i === 2 ? { x: { state: 'skipped', why: { code: 'left_out', params: { why: s('三件事都要配图才看得懂', 'The three things need pictures to be understood') } }, note_id: null } } : i === 5 ? { xiaohongshu: { state: 'written', why: null, note_id: 'pub-1' } } : {} })),
  asking(lang), topic('t-19', { line: 'year', title: s('十二月的阳台还能种什么', 'What still grows on a balcony in December'), claim: s('只要不结冰，菠菜一直能收。', 'Spinach goes on as long as it does not freeze.') })];
};
/** Two weeks in: posts of several topics with their numbers. */
export const published = (lang: Lang = 'en'): PostRow[] => {
  const s = of(lang);
  const out = (p: PostRow, days: number, r: Partial<NoteRead> | null): PostRow => ({ ...p, state: 'published', published_at: ago(days), published_by: 'person', made_at: ago(days, 90), last_read: r && read(Math.max(1, days - 1), r),
    sent: Array.from({ length: p.posts?.length ?? 1 }, (_, n) => ({ n, url: p.kind === 'posts' ? `https://platform.example/status/${n + 1}` : null, at: ago(days) })) });
  return [
    out(post('pub-1', { topic_id: 't-5', title: s('一平米阳台，一年能收多少菜', 'What one square metre yields in a year'), judgment: s('收藏多，读者把它当对照表用。', 'Many saves: readers keep it as a checklist.') }, lang), 4, { shown: 17800, views: 2140, likes: 96, collects: 257, comments: 18, follows: 21 }),
    out(thread('pub-2', { topic_id: 't-5', title: s('一平米阳台，一年能收多少菜', 'What one square metre yields in a year') }, lang), 4, { shown: 5320, likes: 48, comments: 7 }),
    out(post('pub-3', { topic_id: 'gone-1', title: s('浇水浇不死，是盆底的错', 'Overwatering is the pot\'s fault'), pages: 8 }, lang), 7, { views: 1320, likes: 54, collects: 132, comments: 9 }),
    out(thread('pub-4', { topic_id: 'gone-2', title: s('三种土，我各种了一盆番茄', 'Three soils, one tomato plant each'), posts: [THREAD[lang][0]] }, lang), 9, null),
    out(post('pub-5', { topic_id: 'gone-2', title: s('三种土，我各种了一盆番茄', 'Three soils, one tomato plant each') }, lang), 9, { views: 870, likes: 40, collects: 47, comments: 4 })];
};
/** One platform in full, two weeks in. */
export const onePlatform = (lang: Lang = 'en'): ChannelPage => {
  const s = of(lang);
  return channelPage({ notes: [...published(lang).filter((p) => p.channel === 'xiaohongshu'),
    post('rej-1', { state: 'rejected', topic_id: 't-4', made_at: ago(2), title: s('咖啡渣当肥料，一定要先发酵', 'Coffee grounds must be composted first'), score: 6, review: { changes: [], reason: s('只有一次试验，撑不起「一定」。', 'One trial does not carry a "must".') } }, lang),
    post('drop-1', { state: 'dropped', topic_id: 't-9', made_at: ago(5), title: s('我的工具清单', 'My tools') }, lang)],
  comments: [
    comment('c-1', { text: s('盆底打几个孔合适？我家的一直积水', 'How many holes should the pot have? Mine always holds water'), points: [{ text: s('20 厘米的盆打 5 个左右', 'About five for a 20 cm pot'), source: 's1:soil/tests.md' }, { text: s('更要紧的是盆底要垫高，水才走得掉', 'What matters more is a gap underneath, so that the water can leave'), source: 'answer:q2' }] }),
    comment('c-2', { same_as: 'c-1', text: s('同问，几个孔？', 'Same here, how many?') }),
    comment('c-3', { kind: 'disagrees', text: s('不同意，我浇多了就是会烂根', 'I disagree. When I water too much the roots rot'), points: [{ text: s('记录都是夏天的，冬天确实要少浇', 'The log is from summer; in winter pots need less'), source: 's1:soil/2025-log.md' }] })],
  findings: [finding('f-1', { text: s('封面直接写出那个常见的误会，不要写结论。', 'Put the common mistake on the cover, not the conclusion.') }),
    finding('f-2', { about: 'asked', code: 'asked', comment_ids: ['c-1'], params: { question: s('盆底打几个孔合适？', 'How many holes should the pot have?'), n: 2 } })] });
};
