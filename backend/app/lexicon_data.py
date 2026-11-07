"""Default emotion lexicon. Matching is keyword lookup, not story understanding."""

DEFAULT_NEGATIONS = ["没有", "并不", "毫不", "不", "没", "别", "未"]

DEFAULT_EMOTIONS = [
    {
        "key": "anger",
        "name": "愤怒",
        "priority": 1,
        "order": 1,
        "color_light": "#f0d2cb",
        "color_dark": "#6a3a32",
        "keywords": ["生气", "暴怒", "恼火", "气愤", "愤恨"],
    },
    {
        "key": "sadness",
        "name": "悲伤",
        "priority": 2,
        "order": 2,
        "color_light": "#d5e0ea",
        "color_dark": "#2d4254",
        "keywords": ["伤心", "难过", "痛哭", "绝望", "失落"],
    },
    {
        "key": "joy",
        "name": "快乐",
        "priority": 3,
        "order": 3,
        "color_light": "#f3e3c4",
        "color_dark": "#5c4a28",
        "keywords": ["开心", "兴奋", "高兴", "喜悦"],
    },
    {
        "key": "tension",
        "name": "紧张",
        "priority": 4,
        "order": 4,
        "color_light": "#e3d6ea",
        "color_dark": "#463552",
        "keywords": ["紧张", "恐惧", "害怕", "焦虑", "担忧"],
    },
    {
        "key": "calm",
        "name": "平静",
        "priority": 5,
        "order": 5,
        "color_light": "#d7e6dc",
        "color_dark": "#2c4638",
        "keywords": ["安静", "轻松", "放松", "平静"],
    },
    {
        "key": "doubt",
        "name": "疑惑",
        "priority": 6,
        "order": 6,
        "color_light": "#e7e0d2",
        "color_dark": "#4a4336",
        "keywords": ["怀疑", "困惑", "不解", "疑问"],
    },
]

NEUTRAL = {
    "key": "",
    "name": "中性",
    "color_light": "#e7e4df",
    "color_dark": "#3a3834",
}

FUNCTIONS = {
    "normal": "普通场次",
    "setup": "信息铺垫",
    "conflict": "冲突",
    "turn": "重大转折",
    "climax": "情绪高潮",
    "transition": "过渡",
    "ending": "结局收束",
}

STATUSES = {
    "draft": "草稿",
    "recorded": "已录入",
    "pending": "待确认",
    "confirmed": "已确认",
}
