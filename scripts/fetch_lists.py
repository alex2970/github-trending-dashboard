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
- data/awesome_zh.json / data/public_apis_zh.json：中文缓存，
  键为条目 url，值 {name_zh, desc_zh, usage_zh}；只给缓存里没有的
  新条目生成中文，缺失留空、下次再试。

中文生成：走 OpenAI 兼容接口（环境变量 LLM_API_BASE / LLM_API_KEY /
LLM_MODEL 三个都配了才调；没配、调失败或返回不合规都留空、下次再试，
绝不拖垮更新）。简介缺失或只有一两个词的条目，先顺着 url 抓一段真实
介绍（仓库 About 或官网正文）再写，抓不到的只按已有信息写、不展开
编造——和离线回填同一路子。

分类中文名：手写映射表覆盖全部已知分类，映射不到的保留英文原名。
解析容错：跳过目录区（Contents）、Related 区、推广表（APILayer/MCP）、
空行、分隔行与坏行，跳过条数打进日志；解析失败返回非零退出码。
只用 Python 3 标准库。日期一律按北京时间（Asia/Shanghai）。
"""

import json
import os
import re
import sys
import time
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


def llm_configured():
    base = os.environ.get("LLM_API_BASE", "").rstrip("/")
    key = os.environ.get("LLM_API_KEY", "")
    model = os.environ.get("LLM_MODEL", "")
    return (base, key, model) if (base and key and model) else None


OG_RE = re.compile(
    r'<meta\s+property="og:description"\s+content="([^"]*)"', re.I)
TAG_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
TAG2_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def fetch_url_context(url):
    """给简介缺失/过短的新条目顺着 url 抓一段真实介绍（单次尝试）。

    GitHub 仓库取 About（og:description），否则取 raw README 首段；
    其他页面取正文前 600 字。抓不到返回 ""，调用方只按已有信息写，
    不展开编造。失败不抛异常、不拖垮更新。
    """
    try:
        m = re.match(r"https?://github\.com/([^/]+)/([^/#?]+)", url)
        if m:
            owner = m.group(1)
            repo = re.sub(r"\.git$", "", m.group(2))
            try:
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=20) as resp:
                    page = resp.read().decode("utf-8", "ignore")
                om = OG_RE.search(page)
                if om:
                    desc = om.group(1).strip()
                    if len(desc) >= 10:
                        return desc[:400]
            except Exception:
                pass
            for branch in ("main", "master"):
                raw = (f"https://raw.githubusercontent.com/{owner}/{repo}/"
                       f"{branch}/README.md")
                try:
                    req = urllib.request.Request(raw, headers=HEADERS)
                    with urllib.request.urlopen(req, timeout=20) as resp:
                        md = resp.read().decode("utf-8", "ignore")
                except Exception:
                    continue
                for line in md.splitlines():
                    s = line.strip()
                    if not s or s.startswith(("#", "!", "[", "<", "|", ">")):
                        continue
                    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
                    s = re.sub(r"[*_`#]", "", s).strip()
                    if len(s) >= 10:
                        return s[:400]
            return ""
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=20) as resp:
            ctype = resp.headers.get("Content-Type", "")
            if "text" not in ctype:
                return ""
            page = resp.read().decode("utf-8", "ignore")
        text = TAG_RE.sub(" ", page)
        text = TAG2_RE.sub(" ", text)
        text = WS_RE.sub(" ", text).strip()
        return text[:600] if len(text) >= 20 else ""
    except Exception as e:  # noqa: BLE001 - 抓不到就留空
        print(f"  [warn] context fetch failed {url}: {e}", file=sys.stderr)
        return ""


def llm_generate_zh(item, kind, context=""):
    """给一个清单条目生成 name_zh + desc_zh + usage_zh 三字段中文。

    照抄 fetch_trending.py 里 llm_generate_usage 的模式：环境变量
    LLM_API_BASE / LLM_API_KEY / LLM_MODEL 齐了才调；没配、调失败或
    返回不合规都返回 None，调用方留空、下次运行再试。
    有 context（顺着链接抓到的真实介绍）时以它为准写，不编造没有的；
    没有 context 只按英文简介、名字和分类写，不确定的不展开。
    """
    cfg = llm_configured()
    if not cfg:
        return None
    base, key, model = cfg
    if kind == "awesome":
        name_rule = ('name_zh：中文主题名 + "精选资源"，如 "Python 精选资源"；'
                     "英文缩写或品牌名保留原文。")
        desc_rule = ("desc_zh：一句，15-40 字，介绍这个清单收录了什么内容"
                     "（哪些主题的精选资源）。")
    else:
        name_rule = ("name_zh：保留英文原名，后加括号中文小注，如 "
                     '"Cat Facts（猫咪趣闻）"；品牌名不要翻译，只加小注。')
        desc_rule = ("desc_zh：一句，15-40 字，介绍这个 API 提供什么数据或"
                     "功能、里面有什么内容。")
    prompt = (
        "给下面这个清单条目写三字段中文，只输出 JSON，不要别的文字。\n"
        f"清单：{'Awesome 清单' if kind == 'awesome' else '免费 API'}\n"
        f"名字：{item.get('name')}\n"
        f"分类：{item.get('category_zh') or item.get('category')}\n"
        + (f"子类别：{item.get('subcategory')}\n" if item.get('subcategory')
           else "") +
        f"英文简介：{item.get('description') or ''}\n"
        + (f"补充资料（顺着链接抓到的真实介绍）：{context}\n" if context
           else "") +
        name_rule + "\n" +
        desc_rule + "只按简介、分类和补充资料写，不编造没有的功能。\n"
        "usage_zh：一句，15-35 字，写适合谁用、用来做什么，要具体、可操作。\n"
        "三个字段都必须写，不许留空；desc_zh 和 usage_zh 必须是中文，"
        "不许原样照抄英文简介。\n"
        '格式：{"name_zh": "...", "desc_zh": "...", "usage_zh": "..."}'
    )
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
    }).encode("utf-8")
    req = urllib.request.Request(
        base + "/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"},
        method="POST")
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = data["choices"][0]["message"]["content"].strip()
            if text.startswith("```"):
                text = text.strip("`").strip()
                if text.lower().startswith("json"):
                    text = text[4:].strip()
            gen = json.loads(text)
            name_zh = (gen.get("name_zh") or "").strip()
            desc_zh = (gen.get("desc_zh") or "").strip()
            usage_zh = (gen.get("usage_zh") or "").strip()
            if name_zh and desc_zh and usage_zh:
                return {"name_zh": name_zh, "desc_zh": desc_zh,
                        "usage_zh": usage_zh}
            print(f"  [warn] llm empty field for {item.get('url')}",
                  file=sys.stderr)
            return None
        except Exception as e:
            print(f"  [warn] llm generate failed ({attempt + 1}/2) "
                  f"{item.get('url')}: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    return None


def is_thin(item):
    """简介缺失或只有一两个词：生成中文前先顺着链接抓真实介绍。"""
    d = (item.get("description") or "").strip()
    return not d or len(d) < 15 or len(d.split()) <= 2


def generate_missing_zh(items, cache_path, kind):
    """给缓存里没有的条目生成中文（缺的才新生成，失败留空下次再试）。

    环境变量不齐时直接跳过，不报错。缓存文件随 data/ 一起提交。
    """
    cache = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            cache = {}
    if not llm_configured():
        print(f"[{kind}-zh] LLM env not configured, skip "
              f"(cached {len(cache)})")
        return cache
    todo = [it for it in items if it["url"] not in cache]
    print(f"[{kind}-zh] {len(todo)} new urls to generate "
          f"(cached {len(cache)})")
    done = 0
    for it in todo:
        context = fetch_url_context(it["url"]) if is_thin(it) else ""
        gen = llm_generate_zh(it, kind, context)
        if gen:
            cache[it["url"]] = gen
            done += 1
        time.sleep(1)
    if todo:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=1)
        print(f"[{kind}-zh] generated {done} / {len(todo)}")
    return cache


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
    generate_missing_zh(items_a,
                        os.path.join(data_dir, "awesome_zh.json"),
                        "awesome")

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
    generate_missing_zh(items_p,
                        os.path.join(data_dir, "public_apis_zh.json"),
                        "apis")

    print(f"done: awesome {len(items_a)} + public-apis {len(items_p)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
