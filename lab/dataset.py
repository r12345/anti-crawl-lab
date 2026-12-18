"""靶场数据：确定性伪随机生成，保证每次启动数据一致、可复现。"""
from __future__ import annotations

import random
from datetime import datetime, timedelta

REGIONS = ["东城区", "高新区", "滨海新区", "临港片区", "经开区", "青龙县", "云州区", "平城区"]
TOPICS = ["政务服务", "智慧城市", "乡村振兴", "生态治理", "营商环境", "教育医疗", "交通治理", "数字能源"]
THEMES = ["年度重点任务", "专项行动方案", "阶段性成效", "便民举措", "改革试点", "考核评估"]
DEPTS = ["区行政审批局", "区数据和政务服务局", "区住建局", "区农业农村局", "区生态环境分局", "区教育局"]

NEWS_SENTENCES = [
    "今年以来，{region}围绕{topic}累计开展专题调度{n1}次，办结群众诉求{n2}件，按时办结率达到{p}%。",
    "在{theme}推进过程中，{dept}梳理高频事项{n3}项，压减申请材料{n4}份，平均办理时限由{n5}个工作日压缩至{n6}个工作日。",
    "截至{n7}月底，全区已建成便民服务站点{n8}个，覆盖{n9}个社区和{n10}个行政村，群众满意度测评得分{n11}分。",
    "下一步，{region}将聚焦{topic}短板弱项，年内再推出{n12}项务实举措，推动各项任务在基层落地见效。",
    "据介绍，本次{theme}坚持问题导向，建立“清单化管理、项目化推进、销号式落实”工作机制，明确责任单位和完成时限。",
    "现场会上，与会人员实地观摩了{region}{topic}示范点，{dept}负责同志就台账建立、流程再造等情况作了交流发言。",
]

BOOKS = [
    {"id": 1, "title": "星海拾遗", "author": "沈知白", "intro": "旧港口的修表匠与一封迟到二十年的信。"},
    {"id": 2, "title": "长夜书院", "author": "陆观澜", "intro": "山城书院里，每一届学生都要守一个不能说的秘密。"},
    {"id": 3, "title": "山海邮差", "author": "顾青禾", "intro": "一条翻越三座山的邮路，和走了三十年的邮差。"},
]

NOVEL_SENTENCES = [
    "夜色像一层薄薄的盐，落在旧港口的铁皮屋顶上。",
    "他把手里的灯芯拨亮了一点，火苗便顺着一阵穿堂风斜斜地倒向门口。",
    "街尽头的钟楼已经敲过十一下，声音被潮气浸得发闷，像从很远的水底传过来。",
    "柜台后面那本发黄的登记簿摊开着，最后一页的字迹被水汽洇成模糊的一团。",
    "她站在码头边的石阶上，回头看那条被月光照得发白的路，忽然不知道该往哪个方向走。",
    "信封上的邮戳已经看不太清了，只能勉强认出城南支局几个字。",
    "风从海面上过来，带着咸味和柴油的味道，吹得晾在檐下的衣服一阵乱响。",
    "老人没有抬头，只是用指节敲了敲桌面，示意他先坐下来再说。",
    "窗外有卖夜宵的摊子推过，木轮压在青石板上，咯噔咯噔地响了一路。",
    "他忽然想起来，那年冬天也是这样冷，屋檐下垂着整整一排水凌。",
    "谁也没有先开口，屋子里的座钟便一格一格地走着，把人心里的话都敲得沉了下去。",
    "天快亮的时候，山上起了雾，松针上的水珠一颗一颗落了满肩。",
]

TELEGRAPH_SUBJECTS = ["长川科技", "海岳能源", "鼎新材料", "云帆物流", "启明电气", "北辰医药", "青禾食品", "远望智能"]
TELEGRAPH_EVENTS = [
    "拟以{n}亿元投建年产{p}万吨新材料项目",
    "中标{m}亿元重大合同，占上年营收{q}%",
    "前三季度净利润同比增长{p}%",
    "拟回购股份，回购金额不超过{n}亿元",
    "与头部客户签订战略合作协议",
    "获评国家级专精特新“小巨人”企业",
    "拟设立全资子公司布局海外产能",
    "实控人提议以{n}亿元增持公司股份",
]


def _fill(text: str, rng: random.Random) -> str:
    return text.format(
        region=rng.choice(REGIONS),
        topic=rng.choice(TOPICS),
        theme=rng.choice(THEMES),
        dept=rng.choice(DEPTS),
        n=rng.randint(2, 48),
        **{f"n{i}": rng.randint(3, 96) for i in range(1, 13)},
        p=rng.randint(82, 99),
        m=rng.randint(2, 28),
        q=rng.randint(15, 65),
    )


def build_news(count: int = 30, seed: int = 20261218) -> list[dict]:
    rng = random.Random(seed)
    base = datetime(2026, 10, 8, 9, 0)
    items = []
    for i in range(1, count + 1):
        dt = base + timedelta(hours=rng.randint(0, 24 * 45), minutes=rng.randint(0, 59))
        title = f"{rng.choice(REGIONS)}{rng.choice(TOPICS)}{rng.choice(THEMES)}专题会议召开"
        paras = [_fill(rng.choice(NEWS_SENTENCES), rng) for _ in range(rng.randint(3, 5))]
        items.append(
            {
                "id": i,
                "title": title,
                "source": rng.choice(DEPTS),
                "publish_time": dt.strftime("%Y-%m-%d %H:%M"),
                "views": rng.randint(680, 9800),
                "content": "\n\n".join(paras),
            }
        )
    return items


def build_books() -> list[dict]:
    return [dict(b, chapters=6) for b in BOOKS]


def build_chapters(seed: int = 20261219) -> dict[tuple[int, int], dict]:
    rng = random.Random(seed)
    chapters: dict[tuple[int, int], dict] = {}
    ordinal = ["一", "二", "三", "四", "五", "六"]
    for book in build_books():
        for ch in range(1, book["chapters"] + 1):
            paras = []
            for _ in range(rng.randint(5, 7)):
                paras.append("".join(rng.sample(NOVEL_SENTENCES, k=rng.randint(2, 4))).replace("。", "。", 1))
            chapters[(book["id"], ch)] = {
                "book_id": book["id"],
                "book_title": book["title"],
                "chapter_id": ch,
                "title": f"第{ordinal[ch - 1]}章 {rng.choice(['旧信', '钟楼', '潮声', '来客', '山雾', '归途'])}",
                "content": "\n\n".join(paras),
                "words": sum(len(p) for p in paras),
            }
    return chapters


def build_telegraphs(count: int = 45, seed: int = 20261220) -> list[dict]:
    rng = random.Random(seed)
    base = datetime(2026, 12, 17, 8, 30)
    items = []
    for i in range(1, count + 1):
        subj = rng.choice(TELEGRAPH_SUBJECTS)
        event = _fill(rng.choice(TELEGRAPH_EVENTS), rng).replace("。", "")
        body = rng.choice(
            [
                "公司表示，本次事项尚需提交股东大会审议，存在不确定性。",
                "业内人士认为，此举有助于进一步完善产业链布局。",
                "公告显示，相关项目预计于次年投产，达产后将显著提升产能。",
                "公司同时提示，项目实施受市场环境及审批进度影响，敬请投资者注意风险。",
            ]
        )
        ctime = base + timedelta(minutes=13 * i)
        items.append(
            {
                "id": 10000 + i,
                "ctime": ctime.strftime("%Y-%m-%d %H:%M:%S"),
                "subject": subj,
                "content": f"【{subj}：{event}】{body}",
                "stocks": [
                    {"name": subj, "code": f"{rng.randint(600000, 688999)}"},
                ],
            }
        )
    return items
