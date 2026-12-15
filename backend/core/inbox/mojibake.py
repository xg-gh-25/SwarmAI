"""Mail text whose bytes were read as Latin-1 (mojibake), decoded again.

``aws-outlook-mcp`` returns some bodies with their bytes read as Latin-1: Chinese as
``çŽ‹`` (UTF-8 ``王``) or ``²âÊÔ`` (GBK ``测试``), English as ``I\x92m`` (Windows-1252) or
``We¡¦ll`` (Big5). Measured on real mail: the server's converter also **drops every byte
0xAD** (U+00AD, the soft hyphen, when read as Latin-1), so ``中`` (``e4 b8 ad``) arrives as
``e4 b8``, and it keeps real no-break spaces (``&nbsp;``) as lone ``\\xa0`` inside the
mojibake; a strict decode of either fails. ``undo_latin1`` is applied to a body when it is
read (``sources/mail.py``) and to a stored mail item when it is shown (``store.item_out``):
stored rows are not refetched, and the repair is idempotent.

Key public symbols: ``undo_latin1``.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Optional

_LATIN1_HIGH = re.compile(r"[\x80-\xff]")
_CJK = re.compile(r"[\u3400-\u9fff]")
#: a script beyond Latin: Greek, Cyrillic, ..., punctuation, CJK
_NON_LATIN = re.compile(r"[\u0370-\uffff]")
#: what English mojibake holds besides ASCII: no-break spaces, quotes, dashes, middle dot,
#: arrows, math signs (``≤``), full-width forms
_PUNCT = re.compile(r"[\xa0\xb7\xd7\xf7\u2000-\u206f\u2190-\u22ff\u3000-\u303f\uff00-\uffef]")
#: what a GBK body holds besides ideographs: its symbol rows (middle dot, times, Greek,
#: Cyrillic, arrows, box drawing, circled numbers, kana) and its user-defined areas, which
#: decode to private use (measured: a Chinese meeting-notes mail carried two)
_GBK_TEXT = re.compile(r"[\xb7\xd7\xf7\u0391-\u03c9\u0401-\u0451\u2000-\u27bf\u3000-\u33ff"
                       r"\u3400-\u9fff\ue000-\uf8ff\ufe30-\ufe4f\uff00-\uffef]")
#: what Windows-1252 puts in 0x80-0x9F that English mail uses
_CP1252_PUNCT = frozenset("‚„…†‡‰‹‘’“”•–—˜™›€")
#: about the 500 most frequent simplified characters (after modern-Chinese frequency lists),
#: then about 870 more frequent ones and everyday mail words. A lost 0xAD can often be put
#: back in more than one place, each giving GB2312 characters; the reading made of the
#: more frequent ones is taken (measured on the stored mail: ``已经`` instead of ``噎丫``).
_TOP = frozenset(
    "的一是不了在人有我他这个们中来上大为和国地到以说时要就出会可也你对生能而子那得于"
    "着下自之年过发后作里用道行所然家种事成方多经么去法学如都同现当没动面起看定天分还"
    "进好小部其些主样理心她本前开但因只从想实日军者意无力它与长把机十民第公此已工使情"
    "明性知全三又关点正业外将两高间由问很最重并物手应战向头文体政美相见被利什二等产或"
    "新己制身果加西斯月话合回特代内信表化老给世位次度门任常先海通教儿原东声提立及比员"
    "解水名真论处走义各入几口认条平系气题活尔更别打女变四神总何电数安少报才结反受目太"
    "量再感建务做接必场件计管期市直德资命山金指克许统区保至队形社便空决治展马科司五基"
    "眼书非则听白却界达光放强即像难且权思王象完设式色路记南品住告类求据程北边死张该交"
    "规万取拉格望觉术领共确传师观清今切院让识候带导争运笑飞风步改收根干造言联持组每济"
    "车亲极林服快办议往元英士证近失转夫令准布始怎呢存未远叫台单影具罗字爱击流备兵连调"
    "深商算质团集百需价花党华城石级整府离况亚请技际约示复病息究线似官火断精满支视消越"
    "器容照须九增研写称企八功吗包片史委乎查轻易早曾除农找装广显吧阿李标谈吃图念六引历"
    "首医局突专费号尽另周较注语仅考落青随选列"
)
_FREQUENT = frozenset(
    "武红响虽推势参希古众构房半节土投某案黑维革划敢试球职担负责群洋卫宁害温初宣兴防低"
    "云陆族讲协境苦按段双破银旧福施险船阶察审套终配层排适热印奇验修贸货守抓婚预冲误织"
    "普置积恐纪略静河态异波款村曲独营素既判护归副效钱待牌输绝站般纸激杂食衣罪源养伤阳"
    "愿坐酒乐仍短座宝妈追环健康状互惊速板爸余顾帝训江控草端松鲜依停露脸检罚卖朋彼味吸"
    "怕供兄迎录承朝损亿掌楚错树优借退宽财毛例刻客鱼脑跟留乱哪假弟药朱压纳宾授荣顺稳盖"
    "范章含藏顶灵麻诉针缺益怀侧岸姑斗陈刚摇降喜唱烈仔烟碰顿测奋赶陷域移掉港沉奖探汽庭"
    "幸灯鼓蒙惯妻培述盘欢惜虚倒梦典签亮厂讨抗颜跳附巨迹丽伙旅轮锋偏慢秘抱谢恶诗毫箱忙"
    "趣散牛升谁舞彩荒醒途蓝季紧郭森鬼临挂饭伟泽寻欧杀肯泪尚旁婆暗谓佛隐胜努钟补弃诸乡"
    "拿逐肉骨犯迷危柔滑拍篇辆劳邮违沙逃迅凡挥荐暴雄童旋薪敬粮饮宗吉镇烧圣鸡厚羊炮掀讯"
    "眉秀稍恢狂卡赵瓦抢尊伸废丰剧遭秒届剩雪凭唯幅尾涉柱厅握盟捕扩赞玉胡籍汉谷诚抵吹购"
    "献珠厨档亦乃袋肥肃贴竟燃宜夏弹雨洗障赖掘齐墙沟穿鲁遗晨滚坏锁袭懂幕腾踏伏罢胸凉徒"
    "扬貌暂寒耳殊衡阴桥扫赛乘芳佳洞延迟颗渐吴轨蛋灭悲吨猪偷疑鞋污缩悉绕倍兼嘴尖遍晚遇"
    "骑昨嫁截扔劲闹诺患衰麦拥柳盛祖腿挑丈侯扮雅粗阻咱扶丢摸棒碎惟卷嘛摆扑默辛拔裁慰贵"
    "贫洪缓厌甘寄忽剂耐搞纷援毕奏笔牙犹乏陪祥庆蒋鼻桌伍狗筑颇俗狼浓乔呀拜漂哥逼骂翻帽"
    "胞摄扎塞迫赤恩夺奔馆贝堂壁甲舍姓爬汗饱尸丁龙妇怒欲浪播馈缘焦挖暖贡阅迁钢驶插晓杯"
    "傅逆溪鸟醉芬砖壮捐畅冰亩斜宪弱奶妙晶淡悄霸碗聊蛇泥耗悠宿嘉矿奥炸敌娘扭冬丝羽洲侵"
    "燕裂粉膜聚愈仁轰艺腐谱拼叶泰尘疗扣浮讶扰浅瓶绪鹿虎辉晴泡婴井盈舒竞聪裤巴钓潮朵坦"
    "俄亡徐昌塑叹伊竹械夹仰宇姐跨碳闻巧赢骗慧轴辈缝储诊哲闲闭遵炼旗堆挡枪刷葛惑描昏曼"
    "逛芝浩辩杰挤凯墨惠圈棋畏擦裙隔晋贩凌谋堪嘿谊纠阔赏荷乖荡祝缴偶滴叔刑奉酸症泛菜桑"
    "雕瞧蒸鸣邀霜帅帐泄淘脚郑捉杨吞卧艰贯唐骄戏弄宏勇祸屋丑猫泳磨肚吐诞垂艾杜晃挺僧厦"
    "拓俱迪侦泉孩矛堡奈悦撞鉴矩巡谜岩恋戴耕慌遥锐兆搬宴贪鹰宠吊贷蕾阵焰冷熟涨跌递咨询"
    "链您批销票项户署版享册登账店订止抄送税申填核网址详私策"
)
_DROPPED = 0xAD    # the byte aws-outlook-mcp loses
_MAX_REPAIR = 200_000  # bytes; a longer body is only decoded strictly


def undo_latin1(text: str) -> str:
    """``text`` decoded again when its characters are bytes read as Latin-1, else unchanged.

    Repaired only when every character fits in one byte and some are above ASCII (no-break
    spaces aside), then by the first of these that fits the bytes:

    1. UTF-8, strictly.
    2. UTF-8 with the server's losses: a multibyte character one continuation byte short
       gets 0xAD put back (where it fits in more than one place, the place giving the most
       frequent Chinese character); a lone 0xA0 stays a no-break space, also when it ends a
       rare character that is a frequent one with 0xAD put back before the 0xA0; a
       character cut off at the end is dropped unless 0xAD completes it into a frequent
       one; any other byte stays its Latin-1 character. Taken when at least two characters
       decode whole, at most one high byte in 50 is left over, 0xAD was put back no more
       often than characters decoded whole, and the text holds a script beyond Latin.
    3. Windows-1252 English: every 0x80-0x9F character maps to punctuation (’ “ ” – — … •
       ™ €) and no two bytes above 0xA0 are adjacent (as in Chinese GBK or UTF-8 text,
       where a byte in 0x80-0x9F is part of a character).
    4. GB18030 or Big5, strictly, into English whose only non-ASCII is punctuation
       (``today’s``, ``We’ll``).
    5. GBK with the server's losses: the cheapest reading, where frequent characters cost
       least and rare pairs (an ASCII or 0xA0 byte in a pair, user-defined characters) most,
       a lead byte may take a lost 0xAD as its second byte, a lone 0xA0 may be a no-break
       space and a lead byte cut off at the end may be dropped. Taken when it holds two or
       more ideographs, at least 80 % of them GB2312 level 1, every character read from a
       byte pair is Chinese text as in 6, 0xAD was put back for at most one pair in 10, and
       at most one high byte in 50 is left over.
    6. GB18030, strictly, into Chinese text: ideographs with GBK's own symbols and
       user-defined characters (or any GB2312 character).

    In 4 and 6 every 0xA0 is first read as a no-break space (GB2312 and Big5 text never
    holds that byte), then as part of a pair. A body over ``_MAX_REPAIR`` bytes gets only
    1, 3, 4 and 6.

    Real Latin-1 text (``café résumé``, ``Grüße``, ``ação``: only Latin letters and
    punctuation above ASCII, never four in a row) is not tried as GBK (5, 6); it meets none
    of the others either and is returned unchanged, as is
    text holding any character above U+00FF, so a repaired text is never changed again."""
    if not _LATIN1_HIGH.search(text.replace("\xa0", "")):
        return text  # nothing above ASCII but no-break spaces, which HTML bodies are full of
    try:
        raw = text.encode("latin-1")
    except UnicodeEncodeError:
        return text  # already holds real characters above one byte
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    repairs = ((_cp1252, _english, _gbk) if len(raw) > _MAX_REPAIR
               else (_utf8_with_losses, _cp1252, _english, _gbk_with_losses, _gbk))
    if _european(text):
        # German, Portuguese, Nordic text: its accented letters pair with the next byte
        # into ideographs (Grüße → Gr\ue3eae, São → S鉶), so GBK is never tried on it
        repairs = tuple(r for r in repairs if r not in (_gbk_with_losses, _gbk))
    for repair in repairs:
        fixed = repair(raw)
        if fixed is not None:
            return fixed
    return text


#: Latin-1's letters (À-ÿ without × and ÷) and the punctuation European text uses
_LATIN1_TEXT = re.compile(r"[\xc0-\xd6\xd8-\xf6\xf8-\xff\xa0-\xbf]")
_HIGH_RUN = re.compile(r"[\x80-\xff]{4,}")


def _european(text: str) -> bool:
    """Real Latin-1 text: every character above ASCII is a Latin letter or Latin-1
    punctuation, and none stands in a run of four or more. Chinese read as Latin-1 is
    almost all such runs (two bytes per ideograph: ``²âÊÔ`` is 测试), while European words
    carry one or two accented letters between ASCII ones (``Grüße``, ``ação``)."""
    high = _LATIN1_HIGH.findall(text)
    return all(_LATIN1_TEXT.match(c) for c in high) and not _HIGH_RUN.search(text)


def _utf8_size(lead: int) -> int:
    if 0xC2 <= lead <= 0xDF:
        return 2
    if 0xE0 <= lead <= 0xEF:
        return 3
    if 0xF0 <= lead <= 0xF4:
        return 4
    return 0


def _one_char(seq: bytes) -> Optional[str]:
    try:
        ch = seq.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return ch if len(ch) == 1 else None


def _in_gb2312(ch: str) -> bool:
    try:
        ch.encode("gb2312")
        return True
    except UnicodeEncodeError:
        return False


def _rarity(ch: str) -> int:
    """0 for one of the ``_TOP`` characters or GB2312 punctuation, 1 for another frequent
    one, 2 for another GB2312 level-1 (common) ideograph, 3 for the rest of GB2312, else 4."""
    if ch in _TOP:
        return 0
    if ch in _FREQUENT:
        return 1
    try:
        lead = ch.encode("gb2312")[0]
    except UnicodeEncodeError:
        return 4
    if lead in (0xA1, 0xA3):
        return 0
    return 2 if 0xB0 <= lead <= 0xD7 else 3


def _with_dropped(part: bytes) -> Optional[str]:
    """The character ``part`` (a lead byte one continuation short) is with 0xAD put back;
    where it fits in more than one place, the most common Chinese character (``e7 bb`` is
    ``续`` ``e7 bb ad``, not ``筻`` ``e7 ad bb``)."""
    found = [ch for k in range(1, len(part) + 1)
             if (ch := _one_char(part[:k] + bytes([_DROPPED]) + part[k:])) is not None]
    return min(found, key=_rarity) if found else None


def _utf8_with_losses(raw: bytes) -> Optional[str]:
    out: list[str] = []
    whole = put_back = stray = 0
    i, n = 0, len(raw)
    while i < n:
        b = raw[i]
        if b < 0x80:
            j = i + 1
            while j < n and raw[j] < 0x80:
                j += 1
            out.append(raw[i:j].decode("ascii"))
            i = j
            continue
        size = _utf8_size(b)
        if size:
            ch = _one_char(raw[i:i + size])
            if ch is not None and raw[i + size - 1] == 0xA0 and _rarity(ch):
                # ``策`` (e7 ad 96) without its 0xAD, then an &nbsp;, reads as ``疠`` (e7 96 a0)
                other = _with_dropped(raw[i:i + size - 1])
                if other is not None and _rarity(other) < _rarity(ch):
                    out.append(other)
                    put_back += 1
                    i += size - 1
                    continue
            if ch is not None:
                out.append(ch)
                whole += 1
                i += size
                continue
            ch = _with_dropped(raw[i:i + size - 1])
            if i + size - 1 >= n and all(0x80 <= c <= 0xBF for c in raw[i + 1:]) \
                    and (ch is None or i + size - 1 > n or _rarity(ch) > 0):
                break  # a character cut off at the end (an excerpt's limit)
            if ch is not None:
                out.append(ch)
                put_back += 1
                i += size - 1
                continue
        if b != 0xA0:
            stray += 1
        out.append(chr(b))
        i += 1
    fixed = "".join(out)
    if whole < 2 or stray * 50 > whole or put_back > whole or not _NON_LATIN.search(fixed):
        return None
    return fixed


def _cp1252(raw: bytes) -> Optional[str]:
    c1 = [i for i, b in enumerate(raw) if 0x80 <= b <= 0x9F]
    if not c1:
        return None
    if any(bytes([raw[i]]).decode("cp1252", errors="replace") not in _CP1252_PUNCT for i in c1):
        return None
    if any(a > 0xA0 and b > 0xA0 for a, b in zip(raw, raw[1:])):
        return None      # a byte pair of a GBK or UTF-8 character
    return raw.decode("cp1252")


def _chinese_text(fixed: str) -> bool:
    wide = [c for c in fixed if ord(c) > 0x7F and c != "\xa0"]
    return len(_CJK.findall(fixed)) >= 2 and all(_GBK_TEXT.match(c) or _in_gb2312(c) for c in wide)


def _decoded(raw: bytes, encoding: str, nbsp: bool) -> Optional[str]:
    """``raw`` decoded strictly; with ``nbsp``, each 0xA0 is kept as a no-break space
    (GB2312 and Big5 text never holds that byte, so a lone one is an ``&nbsp;``)."""
    try:
        if nbsp:
            return "\xa0".join(part.decode(encoding) for part in raw.split(b"\xa0"))
        return raw.decode(encoding)
    except UnicodeDecodeError:
        return None


def _readings(raw: bytes) -> tuple[bool, ...]:
    return (True, False) if b"\xa0" in raw else (False,)  # an &nbsp; is likelier than a rare pair


def _english(raw: bytes) -> Optional[str]:
    for nbsp in _readings(raw):
        for encoding in ("gb18030", "cp950"):
            fixed = _decoded(raw, encoding, nbsp)
            wide = [c for c in fixed or "" if ord(c) > 0x7F]
            if wide and not _CJK.search(fixed) and all(_PUNCT.match(c) for c in wide):
                return fixed               # English whose only non-ASCII is punctuation (today’s)
    return None


def _gbk(raw: bytes) -> Optional[str]:
    for nbsp in _readings(raw):
        fixed = _decoded(raw, "gb18030", nbsp)
        if fixed is not None and _chinese_text(fixed):
            return fixed                   # Chinese text
    return None


_PAIR_COST = (0.0, 0.5, 1.0, 1.5, 2.0)  # by ``_rarity``


@lru_cache(maxsize=65_536)
def _gbk_pair(lead: int, trail: int) -> tuple[Optional[str], float]:
    """The character a GBK byte pair is and what reading it costs (frequent text costs 0)."""
    try:
        ch = bytes([lead, trail]).decode("gb18030")
    except UnicodeDecodeError:
        return None, 0.0
    if len(ch) != 1:
        return None, 0.0
    if trail < 0x80 or 0xA0 in (lead, trail) or "\ue000" <= ch <= "\uf8ff":
        return ch, 3.0                     # rare: likelier ASCII or an &nbsp; after a lost 0xAD
    return ch, _PAIR_COST[_rarity(ch)]


def _gbk_with_losses(raw: bytes) -> Optional[str]:
    n = len(raw)
    inf = float("inf")
    cost = [inf] * (n + 1)
    step: list[Optional[tuple[int, str, str]]] = [None] * (n + 1)  # (from, text, kind)
    cost[0] = 0.0

    def relax(i: int, j: int, c: float, text: str, kind: str) -> None:
        if cost[i] + c < cost[j]:
            cost[j] = cost[i] + c
            step[j] = (i, text, kind)

    for i in range(n):
        if cost[i] == inf:
            continue
        b = raw[i]
        if b < 0x80:
            relax(i, i + 1, 0.0, chr(b), "ascii")
            continue
        if b == 0xA0:
            relax(i, i + 1, 1.0, "\xa0", "nbsp")
        if 0x81 <= b <= 0xFE:
            if i + 1 < n:
                ch, c = _gbk_pair(b, raw[i + 1])
                if ch is not None:
                    relax(i, i + 2, c, ch, "pair")
            ch, c = _gbk_pair(b, _DROPPED)
            if ch is not None:
                relax(i, i + 1, 2.0 + c, ch, "put_back")
            if i + 1 == n:
                relax(i, n, 2.25, "", "cut")  # a character cut off at the end (unless 0xAD fits well)
        relax(i, i + 1, 8.0, chr(b), "stray")
    parts: list[str] = []
    kinds: dict[str, int] = {}
    pair_chars: list[str] = []
    ideographs = common = 0
    j = n
    while j:
        i, text, kind = step[j]  # type: ignore[misc]
        parts.append(text)
        kinds[kind] = kinds.get(kind, 0) + 1
        if kind in ("pair", "put_back"):
            pair_chars.append(text)
            if _CJK.match(text):
                ideographs += 1
                common += _rarity(text) <= 2
        j = i
    fixed = "".join(reversed(parts))
    pairs = kinds.get("pair", 0)
    if (ideographs < 2 or common < 0.8 * ideographs
            or kinds.get("put_back", 0) * 10 > pairs or kinds.get("stray", 0) * 50 > pairs
            or not all(_GBK_TEXT.match(c) or _in_gb2312(c) for c in pair_chars)):
        return None
    return fixed
