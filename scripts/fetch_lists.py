#!/usr/bin/env python3

"""每日拉取两个公开清单，解析成 data/awesome.json 与 data/public-apis.json。

数据源（raw README，公开，无需 token）：
- sindresorhus/awesome：清单的清单，## 大类、### 无、每条
  `- [名字](链接) - 简介`；无链接的 `- Linux` 这种行是子类别，
  其后缩进的条目归属该子类别。
- public-apis/public-apis：### 分类下有一张
  `API | Description | Auth | HTTPS | CORS | Link` 表，每行一个 API。

输出（随 data/ 一起提交进仓库）：
- data/awesome.json：{fetched_at, source, count, categories, items}，
  item = {category, category_zh, subcategory, name, url, description}
- data/public-apis.json：同上，item =
  {category, category_zh, name, description, auth, https, cors, url}

分类中文名：手写映射表覆盖全部已知分类，映射不到的保留英文原名。
解析容错：跳过目录区（Contents）、Related 区、推广表（APILayer/MCP）、
空行、分隔行与坏行，跳过条数打进日志；解析失败返回非零退出码。
只用 Python 3 标准库。日期一律按北京时间（Asia/Shanghai）。
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

CST = ZoneInfo("Asia/Shanghai") if ZoneInfo else timezone(timedelta(hours=8))

AWESOME_URL = (
    "https://raw.githubusercontent.com/sindresorhus/awesome/main/readme.md"
)
PUBLIC_APIS_URL = (
    "https://raw.githubusercontent.com/public-apis/public-apis/master/README.md"
)

HEADERS = {"User-Agent": "github-trending-dashboard"}

# 分类中文对照：覆盖两个清单的全部已知分类，映射不到的保留英文原名。
AWESOME_ZH = {
    "Platforms": "平台",
    "Programming Languages": "编程语言",
    "Front-End Development": "前端开发",
    "Back-End Development": "后端开发",
    "Computer Science": "计算机科学",
    "Big Data": "大数据",
    "Theory": "理论",
    "Books": "书籍",
    "Editors": "编辑器",
    "Gaming": "游戏",
    "Development Environment": "开发环境",
    "Entertainment": "娱乐",
    "Databases": "数据库",
    "Media": "媒体",
    "Learn": "学习",
    "Security": "安全",
    "Content Management Systems": "内容管理系统",
    "Hardware": "硬件",
    "Business": "商业",
    "Work": "工作",
    "Networking": "网络",
    "Decentralized Systems": "去中心化系统",
    "Health and Social Science": "健康与社会科学",
    "Events": "活动",
    "Testing": "测试",
    "Miscellaneous": "杂项",
}

APIS_ZH = {
    "Animals": "动物",
    "Anime": "动漫",
    "Anti-Malware": "反恶意软件",
    "Art & Design": "艺术与设计",
    "Authentication & Authorization": "认证与授权",
    "Blockchain": "区块链",
    "Books": "书籍",
    "Business": "商业",
    "Calendar": "日历",
    "Cloud Storage & File Sharing": "云存储与文件共享",
    "Continuous Integration": "持续集成",
    "Cryptocurrency": "加密货币",
    "Currency Exchange": "货币兑换",
    "Data Validation": "数据验证",
    "Development": "开发",
    "Dictionaries": "词典",
    "Documents & Productivity": "文档与效率",
    "Email": "邮件",
    "Entertainment": "娱乐",
    "Environment": "环境",
    "Events": "活动",
    "Finance": "金融",
    "Food & Drink": "美食饮品",
    "Games & Comics": "游戏与漫画",
    "Geocoding": "地理编码",
    "Government": "政府",
    "Health": "健康",
    "Jobs": "招聘",
    "Machine Learning": "机器学习",
    "Music": "音乐",
    "News": "新闻",
    "Open Data": "开放数据",
    "Open Source Projects": "开源项目",
    "Patent": "专利",
    "Personality": "性格",
    "Phone": "电话",
    "Photography": "摄影",
    "Programming": "编程",
    "Science & Math": "科学与数学",
    "Security": "安全",
    "Shopping": "购物",
    "Social": "社交",
    "Sports & Fitness": "运动健身",
    "Test Data": "测试数据",
    "Text Analysis": "文本分析",
    "Tracking": "追踪",
    "Transportation": "交通",
    "URL Shorteners": "短链接",
    "Vehicle": "车辆",
    "Video": "视频",
    "Weather": "天气",
}

LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
ITEM_RE = re.compile(
    r"^-\s*\[([^\]]+)\]\(([^)]+)\)(?:\s*[-–—]\s*(.*))?$"
)


def fetch_text(url):
    """拉 raw README；三次重试，失败抛异常（由调用方判死）。"""
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read().decode("utf-8")
        except Exception as e:  # noqa: BLE001 - 网络抖动重试
            last = e
            print(f"  [warn] fetch failed ({attempt + 1}/3) {url}: {e}",
                  file=sys.stderr)
    raise RuntimeError(f"fetch failed after 3 tries: {url}: {last}")


def parse_awesome(text):
    """解析 sindresorhus/awesome 的 readme.md。

    规则：## 大类（跳过 Contents、Related 起全部不要）；顶格 `- [名](链) - 简介`
    是条目；顶格无链接的 `- Linux` 是子类别；缩进的 `- [名](链)` 归属当前
    子类别；目录里的锚点链接（url 以 # 开头）跳过。
    返回 (items, skipped)。
    """
    items = []
    skipped = 0
    category = None
    subcategory = ""
    seen = set()

    for line in text.splitlines():
        if line.startswith("## "):
            name = line[3:].strip()
            if name == "Related":
                break
            category = None if name == "Contents" else name
            subcategory = ""
            continue
        if category is None:
            continue

        stripped = line.lstrip("\t ")
        indent = len(line) - len(stripped)
        if not stripped.startswith("- "):
            continue

        m = ITEM_RE.match(stripped)
        if m:
            name, url, desc = m.group(1).strip(), m.group(2).strip(), \
                (m.group(3) or "").strip()
            if not name or not url or url.startswith("#"):
                skipped += 1
                continue
            key = (name, url)
            if key in seen:
                skipped += 1
                continue
            seen.add(key)
            items.append({
                "category": category,
                "category_zh": AWESOME_ZH.get(category, category),
                "subcategory": subcategory,
                "name": name,
                "url": url,
                "description": desc,
            })
        elif indent == 0 and not stripped.startswith("- ["):
            # 顶格无链接行：子类别标题，如 `- Linux`
            subcategory = stripped[2:].strip()
        else:
            skipped += 1

    return items, skipped


def parse_public_apis(text):
    """解析 public-apis/public-apis 的 README.md。

    规则：只认 ### 分类下的表；表头须含 API / Description / Auth /
    HTTPS / CORS 才认（推广区的 APILayer 表、MCP Servers 表不在 ### 下
    或表头不符，自然跳过）；行须 `| [名](链) | 简介 | Auth | HTTPS | CORS |`
    （Link 列可有可无），Auth/HTTPS/CORS 去掉反引号。
    返回 (items, skipped)。
    """
    items = []
    skipped = 0
    category = None
    in_table = False

    for line in text.splitlines():
        if line.startswith("## "):
            category = None
            in_table = False
            continue
        if line.startswith("### "):
            category = line[4:].strip()
            in_table = False
            continue
        if category is None:
            continue
        if line.startswith("**["):
            in_table = False
            continue

        stripped = line.strip()
        if not in_table:
            # 认表头：API | Description | Auth | HTTPS | CORS
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if len(cells) >= 5 and cells[0] == "API" \
                    and cells[1] == "Description" and cells[2] == "Auth":
                in_table = True
            continue

        if not stripped.startswith("|"):
            if stripped:
                in_table = False
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) >= 5 and set(cells[0]) <= set(":- "):
            continue  # 分隔行 |:---|:---|...
        if len(cells) < 5:
            skipped += 1
            continue
        m = LINK_RE.search(cells[0])
        if not m:
            skipped += 1
            continue
        name, url = m.group(1).strip(), m.group(2).strip()
        if not name or not url or url.startswith("#"):
            skipped += 1
            continue
        # 6 列时末列是 Link，有链接就以它为准（文档页比首页更直接）
        if len(cells) >= 6:
            lm = LINK_RE.search(cells[5])
            if lm:
                url = lm.group(2).strip()
        auth = cells[2].strip("`").strip()
        https = cells[3].strip("`").strip()
        cors = cells[4].strip("`").strip()
        items.append({
            "category": category,
            "category_zh": APIS_ZH.get(category, category),
            "name": name,
            "description": cells[1],
            "auth": auth,
            "https": https,
            "cors": cors,
            "url": url,
        })

    return items, skipped


def summarize(items):
    """按分类汇总条数，保持首次出现顺序。"""
    cats = []
    counts = {}
    for it in items:
        key = (it["category"], it["category_zh"])
        if key not in counts:
            counts[key] = 0
            cats.append({"name": key[0], "name_zh": key[1], "count": 0})
        counts[key] += 1
    for c in cats:
        c["count"] = counts[(c["name"], c["name_zh"])]
    return cats


def write_payload(path, source, items, now):
    payload = {
        "fetched_at": now.strftime("%Y-%m-%d %H:%M") + " CST",
        "source": source,
        "count": len(items),
        "categories": summarize(items),
        "items": items,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return payload


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(root, "data")
    os.makedirs(data_dir, exist_ok=True)
    now = datetime.now(CST)

    # 本地调试：python3 scripts/fetch_lists.py [awesome.md] [public-apis.md]
    # 传了本地文件就读文件，没传就拉 raw URL。
    awesome_text = None
    apis_text = None
    if len(sys.argv) > 1:
        with open(sys.argv[1], encoding="utf-8") as f:
            awesome_text = f.read()
    if len(sys.argv) > 2:
        with open(sys.argv[2], encoding="utf-8") as f:
            apis_text = f.read()

    print("[awesome] fetching...")
    if awesome_text is None:
        awesome_text = fetch_text(AWESOME_URL)
    items_a, skip_a = parse_awesome(awesome_text)
    print(f"[awesome] parsed {len(items_a)} items, skipped {skip_a} lines")
    if len(items_a) < 100:
        print(f"[error] awesome items too few: {len(items_a)}",
              file=sys.stderr)
        return 1
    write_payload(os.path.join(data_dir, "awesome.json"),
                  AWESOME_URL, items_a, now)
    print(f"[awesome] wrote data/awesome.json "
          f"({len(summarize(items_a))} categories)")

    print("[public-apis] fetching...")
    if apis_text is None:
        apis_text = fetch_text(PUBLIC_APIS_URL)
    items_p, skip_p = parse_public_apis(apis_text)
    print(f"[public-apis] parsed {len(items_p)} items, skipped {skip_p} lines")
    if len(items_p) < 500:
        print(f"[error] public-apis items too few: {len(items_p)}",
              file=sys.stderr)
        return 1
    write_payload(os.path.join(data_dir, "public-apis.json"),
                  PUBLIC_APIS_URL, items_p, now)
    print(f"[public-apis] wrote data/public-apis.json "
          f"({len(summarize(items_p))} categories)")

    print(f"done: awesome {len(items_a)} + public-apis {len(items_p)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
