from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field
from typing import Any

import requests

# (keyword, severity) -- positive severity means more helpful/blessing, negative means nastier.
_BAD_KEYWORDS: list[tuple[str, int]] = [
    # Bosses / Monsters
    ("鼠巨魔", -4),
    ("混沌卵", -4),
    ("腐化之父", -4),
    ("暴风鼠魔", -4),
    ("牛头人", -4),
    ("怪物", -4),
    ("怨恨", -4),
    ("rat ogre", -4),
    ("chaos spawn", -4),
    ("bile troll", -4),
    ("stormfiend", -4),
    ("minotaur", -4),
    ("monster", -4),
    ("boss", -4),
    # Patrols / Elites
    ("巡逻", -3),
    ("混沌勇士", -3),
    ("暴风鼠", -2),
    ("黑鼠", -2),
    ("精英", -2),
    ("旗手", -2),
    ("patrol", -3),
    ("chaos warrior", -3),
    ("stormvermin", -2),
    ("elite", -2),
    ("standard bearer", -2),
    ("bestigor", -2),
    # Specials
    ("刺客", -3),
    ("钩鼠", -3),
    ("毒风", -2),
    ("机枪鼠", -2),
    ("喷火鼠", -2),
    ("瘟疫僧", -2),
    ("吸血鬼", -2),
    ("蚂蟥", -2),
    ("水蛭", -2),
    ("旋风", -2),
    ("特感", -2),
    ("assassin", -3),
    ("gutter runner", -3),
    ("packmaster", -3),
    ("hookrat", -3),
    ("globadier", -2),
    ("gas rat", -2),
    ("ratling", -2),
    ("warpfire", -2),
    ("plague monk", -2),
    ("leech", -2),
    ("blightstormer", -2),
    ("special", -2),
    # Hordes / Debuffs / Curses
    ("鼠潮", -2),
    ("尸潮", -2),
    ("兽人", -2),
    ("潮水", -2),
    ("诅咒", -2),
    ("失明", -3),
    ("失血", -2),
    ("扣血", -2),
    ("伤害", -2),
    ("中毒", -2),
    ("燃烧", -2),
    ("减速", -1),
    ("无力", -2),
    ("horde", -2),
    ("ambush", -2),
    ("swarm", -2),
    ("curse", -2),
    ("darkness", -2),
    ("drain", -2),
    ("damage", -2),
    ("bleed", -2),
    ("poison", -2),
    ("slow", -1),
    # Twitch flavor titles
    ("恐怖触手", -4),
    ("横冲直撞", -4),
    ("子弹横飞", -3),
    ("屏住呼吸", -3),
    ("燃烧殆尽", -3),
    ("全员上车", -3),
    ("释放奴隶", -2),
    ("定身", -3),
    ("定时炸弹", -2),
    ("奸奇孪生", -3),
    ("戏法之神", -2),
    ("流血", -2),
    ("紫风", -2),
    ("狂蛮", -2),
    ("hold your breath", -3),
    ("kill it with fire", -3),
    ("all aboard", -3),
    ("release the slaves", -2),
]

_GOOD_KEYWORDS: list[tuple[str, int]] = [
    ("麻袋鼠", 2),
    ("暴击", 3),
    ("不死", 4),
    ("无限弹药", 3),
    ("无限破片", 3),
    ("临时生命", 4),
    ("永久血量", 4),
    ("治疗", 4),
    ("疗伤", 4),
    ("医疗", 4),
    ("回血", 4),
    ("医疗包", 4),
    ("燃烧弹", 2),
    ("火炸弹", 2),
    ("药剂", 3),
    ("药水", 3),
    ("赐福", 3),
    ("祝福", 3),
    ("复活", 4),
    ("无敌", 4),
    ("冷却", 3),
    ("大招", 3),
    ("炸弹", 2),
    ("弹药", 2),
    ("力量", 2),
    ("速度", 2),
    ("专注", 2),
    ("补给", 3),
    ("护盾", 3),
    ("朝圣", 2),
    ("硬币", 2),
    ("healing", 4),
    ("heal", 4),
    ("draught", 3),
    ("medkit", 4),
    ("medical", 4),
    ("blessing", 3),
    ("boon", 3),
    ("revive", 4),
    ("potion", 3),
    ("bomb", 2),
    ("ammo", 2),
    ("ammunition", 2),
    ("strength", 2),
    ("speed", 2),
    ("concentration", 2),
    ("cooldown", 3),
    ("invulnerab", 4),
    ("pilgrim", 2),
    ("coin", 2),
]

# Previous versions represented a deleted built-in only by its absence.
PREVIOUS_SEED = dict(_GOOD_KEYWORDS + _BAD_KEYWORDS)

# 50 event names plus the spelling without the initial apostrophe in 'Eavy Metal.
EN_EVENTS = {
    -4: ("all the rage", "bad indigestion", "the bloodkine wakes", "fire and fury", "writhing horror"),
    -3: ("all aboard the wild ride", "blackfurs on parade", "cruel hooks", "'eavy metal",
         "eavy metal", "gunline", "hold your breath", "kill it with fire", "sneaking, stabbing",
         "soul drinkers", "unstable breed", "berserker band", "pestilens hymn",
         "blood loss", "curse of anraheir", "curse of the rat", "curse of tainted blood",
         "darkness of heresy", "massed tangling thorns", "tzeentchian twins", "lightning strike"),
    -2: ("release the slaves", "act on instinct", "curse of comradeship", "mark of khorne",
         "tangling thorn", "ranald's sparking gift", "weapons ablaze", "chasing spirit"),
    4: ("blessing of regeneration", "earth blood", "glittering robe", "healing draught", "medical supplies"),
    3: ("fozzrik's fantastic fulminate", "guns blazing", "savage beast of horrors",
        "boon of concentration", "boon of speed", "boon of strength"),
    2: ("potion of concentration", "potion of speed", "potion of strength", "bomb",
        "incendiary bomb", "treasure hunt"),
}
ZH_EVENTS = {
    -4: ("恐怖触手", "横冲直撞", "消化不良", "怒火", "狂怒"),
    -3: ("子弹横飞", "屏住呼吸", "燃烧殆尽", "全员上车", "重金属", "黑毛", "残酷之钩", "潜行", "背刺", "噬魂",
         "瘟疫赞歌", "圣歌", "不稳定", "狂战士", "失血", "安拉赫尔", "异端黑暗", "黑暗降临", "暗无天日",
         "荆棘", "缠绕", "雷击", "闪电"),
    -2: ("释放奴隶", "凭直觉", "本能", "袍泽", "同袍", "恐虐", "拉纳德", "追魂", "幽灵"),
    4: ("再生祝福", "大地之血", "闪耀长袍", "医疗用品", "治疗药水"),
    3: ("全火力", "火力全开", "神圣"),
    2: ("寻宝", "宝藏", "速度药水", "力量药水", "专注药水", "碎片手雷", "破片手雷"),
}
EVENTS = {name: val for group in (EN_EVENTS, ZH_EVENTS)
          for val, names in group.items() for name in names}
_SEED = PREVIOUS_SEED | EVENTS
_GOOD_KEYWORDS = [(k, v) for k, v in _SEED.items() if v > 0]
_BAD_KEYWORDS = [(k, v) for k, v in _SEED.items() if v < 0]

_TAG_INLINE_RE = re.compile(r"(?<![A-Za-z0-9])[#＃]\s*([A-Ea-e])(?![A-Za-z0-9])")


@dataclass
class VoteOption:
    tag: str  # "#A" .. "#E"
    text: str
    score: int = 0
    kind: str = "neutral"  # "good" | "bad" | "neutral"
    matched: list[str] = field(default_factory=list)


@dataclass
class Decision:
    choice: str  # "#A" .. "#E"
    reason: str
    comment: str
    source: str  # "rules" | "llm" | "manual"
    options: list[dict[str, Any]]
    team_hp_summary: str


def _normalize_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    # Grouped character boxes may introduce whitespace between Chinese glyphs.
    cjk = r"[\u4e00-\u9fff：，。！？；、（）【】《》“”‘’]"
    prev = None
    while prev != cleaned:
        prev = cleaned
        cleaned = re.sub(rf"({cjk})\s+({cjk})", r"\1\2", cleaned)
    return cleaned


_COUNTDOWN = re.compile(r"\d+\s*(?:s|秒)?", re.I)


def _pieces(line):
    """Keep each OCR word's true horizontal extent, including a split '#' + letter."""
    words = []
    for w in line.get("words") or [line]:
        text = str(w.get("text", "")).strip()
        if not text:
            continue
        x = float(w.get("x", w.get("cx", line["cx"])))
        width = float(w.get("width", w.get("w", 0)))
        cx = float(w.get("cx", x + width / 2))
        left = x if "x" in w else cx - width / 2
        right = left + width if width else 2 * cx - left
        y = float(w.get("y", line["y"]))
        if words and words[-1][0] in ("#", "＃") and re.fullmatch("[A-Ea-e]", text):
            prefix, left, _, y = words.pop()
            text = prefix + text
        words.append((text, left, right, y))

    for text, left, right, y in words:
        # Usually each tag occupies one word. A fused word only has one bounding box.
        # RapidOCR sometimes emits a single compact countdown like "#A34#B".
        if re.fullmatch(r"(?:[#＃][A-Ea-e]\s*\d*\s*){2,5}", text):
            matches = list(re.finditer(r"[#＃]([A-Ea-e])", text))
        else:
            matches = list(_TAG_INLINE_RE.finditer(text))
        pos = 0
        for match in matches:
            if text[pos:match.start()].strip():
                yield text[pos:match.start()].strip(), left, y, None
            cx = left + (right-left) * (match.start()+match.end()) / (2*len(text))
            yield match.group(), cx, y, match[1].upper()
            pos = match.end()
        if text[pos:].strip():
            yield text[pos:].strip(), left+(right-left)*(pos+len(text))/(2*len(text)), y, None


def _horizontal(items, img_w, img_h):
    rows = [list(_pieces(line)) for line in items]
    anchors = [(tag, cx, y) for row in rows for _, cx, y, tag in row if tag]
    if len({a[0] for a in anchors}) < 2:
        return None
    xs = [a[1] for a in anchors]
    ys = [a[2] for a in anchors]
    if (max(ys)-min(ys) > max(36, .18*(img_h or 0)) or
            max(xs)-min(xs) < max(80, .15*(img_w or 0))):
        return None

    columns = {tag: [] for tag, _, _ in anchors}
    for line, row in zip(items, rows):
        if _COUNTDOWN.fullmatch(line["text"]):
            continue
        # Group words within a line before sorting rows, so glyph y jitter cannot
        # scramble the reading order or concatenate the two sides of the HUD.
        groups = {}
        for text, cx, y, tag in row:
            if tag or y < min(ys)-25 or _COUNTDOWN.fullmatch(text):
                continue
            nearest = min(anchors, key=lambda a: abs(cx-a[1]))[0]
            groups.setdefault(nearest, []).append((cx, text))
        for tag, words in groups.items():
            # Preserve punctuation and English spacing when this is a single
            # description box. Split fused rows only where the columns demand it.
            text = line["text"] if len(groups)==1 and len(words)==len(row) else " ".join(t for _,t in sorted(words))
            columns[tag].append((line["y"], min(words)[0], text))
    return [classify_option("#"+tag, _normalize_text(" ".join(t for _, _, t in sorted(parts))))
            for tag, parts in sorted(columns.items())]


def parse_vote_options(ocr_lines: list[dict[str, Any]] | None, raw_text: str = "",
                       img_w: int = 0, img_h: int = 0) -> list[VoteOption]:
    """Use positioned words for horizontal HUDs and keep the vertical/text fallback."""
    if ocr_lines:
        items = [
            {
                **item,
                "text": str(item.get("text", "")).strip(),
                "x": float(item.get("x", item.get("cx", 0.0))),
                "cx": float(item.get("cx", item.get("x", 0.0) + item.get("width", 0.0)/2)),
                "y": float(item.get("y", 0.0)),
            }
            for item in ocr_lines
            if str(item.get("text", "")).strip()
        ]
        horizontal = _horizontal(items, img_w, img_h)
        if horizontal is not None:
            return horizontal

        sorted_lines = sorted(items, key=lambda item: (item["y"], item["x"]))
        lines_text = [item["text"] for item in sorted_lines]
    elif raw_text:
        lines_text = [line.strip() for line in raw_text.splitlines() if line.strip()]
    else:
        lines_text = []

    options: dict[str, list[str]] = {}
    current_letter: str | None = None

    for line in lines_text:
        matches = list(_TAG_INLINE_RE.finditer(line))
        if matches:
            for idx, m in enumerate(matches):
                letter = m.group(1).upper()
                start = m.end()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(line)
                snippet = line[start:end].strip(" :：.-—|")
                options.setdefault(letter, [])
                if snippet and not _COUNTDOWN.fullmatch(snippet):
                    options[letter].append(snippet)
            current_letter = matches[0].group(1).upper() if len(matches) == 1 else None
        elif current_letter is not None:
            # Skip obvious countdown / header noise if it looks purely numeric.
            if re.fullmatch(r"\d+\s*(s|秒)?", line.lower()):
                continue
            options[current_letter].append(line)

    result: list[VoteOption] = []
    for letter in ["A", "B", "C", "D", "E"]:
        if letter in options:
            merged = _normalize_text(" ".join(options[letter]))
            opt = classify_option(f"#{letter}", merged)
            result.append(opt)
    return result


def classify_option(tag: str, text: str, good=_GOOD_KEYWORDS, bad=_BAD_KEYWORDS) -> VoteOption:
    lower = " ".join(text.lower().replace("’", "'").split())
    compact = re.sub(r"\s+", "", lower)
    score = 0
    matched: list[str] = []
    # An exact title takes its live dictionary weight once. Otherwise preserve
    # additive substring scoring for descriptions and legacy generic keywords.
    exact = compact if compact in EVENTS else lower
    for kw, weight in (*good, *bad):
        if exact in EVENTS and kw == exact:
            score = weight
            matched = [f"{kw}({weight:+d})"]
            break
        hay = compact if any("\u4e00" <= ch <= "\u9fff" for ch in kw) else lower
        if kw in hay:
            score += weight
            matched.append(f"{kw}({weight:+d})")
    if score >= 2:
        kind = "good"
    elif score <= -1:
        kind = "bad"
    else:
        kind = "neutral"
    return VoteOption(tag=tag, text=text, score=score, kind=kind, matched=matched)


def summarize_hp(hp_stats: dict[str, Any] | None) -> tuple[float | None, int, str]:
    """Return (avg_hp_ratio_0_1, low_count, human_readable_summary)."""
    if not hp_stats:
        return None, 0, "未知（还没收到血条数据）"
    bars = hp_stats.get("bars")
    if isinstance(bars, list) and bars:
        ratios: list[float] = []
        low_count = 0
        parts: list[str] = []
        for idx, b in enumerate(bars, start=1):
            r = max(0.0, min(1.0, float(b.get("ratio", 0.0))))
            down = bool(b.get("down", False))
            ratios.append(r)
            if down or r < 0.35:
                low_count += 1
            status = "倒/危" if down else f"{int(round(r * 100))}%"
            parts.append(f"P{idx}:{status}")
        avg = sum(ratios) / len(ratios)
        return avg, low_count, " | ".join(parts)

    avg_raw = hp_stats.get("avg_ratio")
    if avg_raw is None:
        return None, 0, "未知"
    avg = max(0.0, min(1.0, float(avg_raw)))
    low_count = 1 if avg < 0.35 else 0
    return avg, low_count, f"估算均血 {int(round(avg * 100))}%"


_COMMENTS_BAD = [
    "看你们走位这么嚣张，爪子痒了，来点刺激的。",
    "猫猫决定稍微抬高一点血压。",
    "反正你们看起来挺闲的，给你们找点活干。",
    "这局太安静了，不如加点料。",
]
_COMMENTS_GOOD = [
    "行吧，看在快翻车的份上，本喵大发慈悲赏一口。",
    "别说我不疼你们，拿好补给继续坐牢。",
    "这波先救一下，待会儿再坑你们才有趣。",
    "尾巴一甩，给你发点甜头。",
]
_COMMENTS_NEUTRAL = [
    "盲眼踩键盘时间到，就你了！",
    "两个看起来都挺顺眼的，抛个猫爪子决定。",
    "看不清字也没关系，直觉选这个！",
]


class DirectorEngine:
    def __init__(self, personality: str = "mischievous", llm_cfg: dict[str, Any] | None = None, rng: random.Random | None = None) -> None:
        self.personality = personality
        self.llm_cfg = llm_cfg or {}
        self.rng = rng or random.Random()
        self.bad_streak = 0
        self.good_streak = 0
        self.last_choice: str | None = None

    def fork(self, personality: str | None = None, llm_cfg: dict[str, Any] | None = None) -> DirectorEngine:
        """Create an isolated snapshot for off-thread decision while advancing the parent RNG."""
        child = DirectorEngine(
            personality=self.personality if personality is None else personality,
            llm_cfg={} if llm_cfg is None else dict(llm_cfg),
            rng=random.Random(self.rng.getrandbits(256)),
        )
        child.bad_streak = self.bad_streak
        child.good_streak = self.good_streak
        child.last_choice = self.last_choice
        return child

    def decide(self, options: list[VoteOption], hp_stats: dict[str, Any] | None = None) -> Decision:
        avg_hp, low_count, hp_summary = summarize_hp(hp_stats)

        # Optional cheap text-only LLM hook (0 image tokens!)
        if self.llm_cfg.get("enabled") and self.llm_cfg.get("base_url") and self.llm_cfg.get("api_key") and self.llm_cfg.get("model"):
            llm_decision = self._decide_with_llm(options, hp_summary)
            if llm_decision is not None:
                self._record_outcome(llm_decision.choice, options)
                return llm_decision

        chosen, reason = self._decide_with_rules(options, avg_hp, low_count)
        self._record_outcome(chosen.tag, options)

        if chosen.kind == "bad":
            comment = self.rng.choice(_COMMENTS_BAD)
        elif chosen.kind == "good":
            comment = self.rng.choice(_COMMENTS_GOOD)
        else:
            comment = self.rng.choice(_COMMENTS_NEUTRAL)

        return Decision(
            choice=chosen.tag,
            reason=reason,
            comment=comment,
            source="rules",
            options=[
                {"tag": o.tag, "text": o.text, "score": o.score, "kind": o.kind, "matched": o.matched}
                for o in options
            ],
            team_hp_summary=hp_summary,
        )

    def _decide_with_rules(self, options: list[VoteOption], avg_hp: float | None, low_count: int) -> tuple[VoteOption, str]:
        p = self.personality

        # If all options look neutral (e.g. player target vote #A..#D or Chaos Wastes route vote)
        if all(o.kind == "neutral" for o in options):
            chosen = self.rng.choice(options)
            return chosen, f"选项偏中性/目标分配/路线，{p} 模式下随机挑中 {chosen.tag}"

        min_score = min(o.score for o in options)
        max_score = max(o.score for o in options)
        nastiest = self.rng.choice([o for o in options if o.score == min_score])
        kindest = self.rng.choice([o for o in options if o.score == max_score])

        if p == "cruel":
            return nastiest, f"黑心模式：专挑得分最低（最狠 {nastiest.score:+d}）的 {nastiest.tag}"

        if p == "chaos":
            chosen = self.rng.choice(options)
            return chosen, f"纯疯猫模式：无视血量纯随机拍板 {chosen.tag}"

        if p == "merciful":
            if (avg_hp is not None and avg_hp < 0.7) or low_count >= 1 or self.bad_streak >= 1:
                return kindest, f"心软模式：队伍有压力或刚挨过坑，优先给最好的 {kindest.tag}（{kindest.score:+d}）"
            if self.rng.random() < 0.65:
                return kindest, f"心软模式：偏爱发福利 {kindest.tag}（{kindest.score:+d}）"
            return nastiest, f"心软模式：难得健康，皮一下选 {nastiest.tag}（{nastiest.score:+d}）"

        # Default: "mischievous" (调皮哈基米)
        if self.bad_streak >= 2:
            if kindest.score > nastiest.score and self.rng.random() < 0.75:
                return kindest, f"调皮模式：已连坑 {self.bad_streak} 轮，先收爪放水选 {kindest.tag}"
        if low_count >= 2 or (avg_hp is not None and avg_hp < 0.35):
            if self.rng.random() < 0.6:
                return kindest, f"调皮模式：队伍残血严重（均血 {int(avg_hp*100) if avg_hp is not None else '?'}%），大发慈悲选 {kindest.tag}"
            return nastiest, f"调皮模式：残血也要摇硬币补刀！选中 {nastiest.tag}"
        if avg_hp is not None and avg_hp >= 0.70:
            if self.rng.random() < 0.78:
                return nastiest, f"调皮模式：队伍血很健康（均血 {int(avg_hp*100)}%），趁机搞事选 {nastiest.tag}"
            return kindest, f"调皮模式：难得心情好，假装温柔选 {kindest.tag}"
        if self.rng.random() < 0.60:
            return nastiest, f"调皮模式：日常偏坏，选了 {nastiest.tag}（{nastiest.score:+d}）"
        return kindest, f"调皮模式：顺手帮一把，选了 {kindest.tag}（{kindest.score:+d}）"

    def _record_outcome(self, tag: str, options: list[VoteOption]) -> None:
        self.last_choice = tag
        picked = next((o for o in options if o.tag == tag), None)
        if picked is None:
            return
        if picked.kind == "bad":
            self.bad_streak += 1
            self.good_streak = 0
        elif picked.kind == "good":
            self.good_streak += 1
            self.bad_streak = 0

    def _decide_with_llm(self, options: list[VoteOption], hp_summary: str) -> Decision | None:
        base_url = str(self.llm_cfg["base_url"]).rstrip("/")
        url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        valid_tags = [o.tag for o in options]
        opts_text = "\n".join(f"{o.tag}: {o.text}" for o in options)
        sys_prompt = (
            f"你是《战锤：末世鼠疫2》Twitch 模式的猫猫导演（风格：{self.personality}）。"
            f"根据队伍血量与投票选项，只返回一个 JSON 对象：{{\"choice\":\"#A\",\"reason\":\"简短理由\",\"comment\":\"一句俏皮吐槽\"}}。"
            f"choice 必须是 {valid_tags} 之一。"
        )
        user_prompt = f"队伍状态：{hp_summary}\n连坑计数：{self.bad_streak}\n选项：\n{opts_text}"
        try:
            resp = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {self.llm_cfg['api_key']}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.llm_cfg["model"],
                    "temperature": 0.7,
                    "max_tokens": 180,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                allow_redirects=False, timeout=float(self.llm_cfg.get("timeout_sec", 5.0)),
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            match = re.search(r"\{.*\}", content, flags=re.DOTALL)
            if not match:
                return None
            data = json.loads(match.group(0))
            choice = str(data.get("choice", "")).strip().upper()
            if not choice.startswith("#"):
                choice = f"#{choice}"
            if choice not in valid_tags:
                return None
            return Decision(
                choice=choice,
                reason=str(data.get("reason", "LLM 决断"))[:120],
                comment=str(data.get("comment", ""))[:120],
                source="llm",
                options=[
                    {"tag": o.tag, "text": o.text, "score": o.score, "kind": o.kind, "matched": o.matched}
                    for o in options
                ],
                team_hp_summary=hp_summary,
            )
        except Exception:
            return None
