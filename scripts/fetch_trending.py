#!/usr/bin/env python3

"""每日抓取 GitHub 热门项目，按分类存成 data/YYYY-MM-DD.json。


数据源：GitHub Search API（公开接口）。

- 有 GITHUB_TOKEN 时走认证额度（搜索 30 次/分钟），无 token 时 10 次/分钟，脚本自带间隔。

- “热门”口径：近 60 天内创建、按 stars 排序的前 10；不足 10 个时放宽到 180 天。

  总榜：近 30 天创建且 stars > 300，按 stars 排序的前 10。

- “Star 榜”口径：同分类下不限创建时间、按 stars 排序的前 10（总榜则为全站
  stars 最高的 10 个）；每个分类的热榜下方单独一段展示，热榜本身不动。

- 输出：data/<日期>.json、data/latest.json、data/index.json（日期清单）。

- 去重：当天榜单内容和上次完全一样时，不另存日期文件，index.json 记
  alias（今天 -> 上次日期），页面按 alias 取数；git 本来也会把相同内容
  只存一份 blob，所以重复天基本不占空间。

- 日期一律按北京时间（Asia/Shanghai）。

- 简介翻译：英文 description 翻成中文存 description_zh，翻译结果缓存在
  data/translations.json（按原文去重，缺的才新翻），失败时留空、下次再试。

- 用途与灵感：每个项目再写两句中文 usage_zh（可以用在哪里、适合谁用）
  和 inspiration_zh（拿它能想到的灵感、可以做的事），缓存在
  data/usages.json（按 full_name 去重，缺的才新生成）。
  生成走 OpenAI 兼容接口（环境变量 LLM_API_BASE / LLM_API_KEY /
  LLM_MODEL，配了才调，没配或失败就留空、下次再试；日常回填走便宜
  模型离线跑完随 data/ 一起提交）。前端卡片在中文简介下显示
  “用途：…”和“灵感：…”，老数据没有这两个字段时整行不显示。
"""

import json

import os
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


CST = ZoneInfo("Asia/Shanghai") if ZoneInfo else timezone(timedelta(hours=8))
API = "https://api.github.com/search/repositories"

CATEGORIES = [
    {"id": "all", "name": "总榜", "icon": "🔥", "desc": "近 30 天创建、最受关注的新项目",
     "queries": ["stars:>300"]},

    {"id": "office", "name": "办公效率", "icon": "📋", "desc": "笔记、待办、文档与效率工具",
     "topics": ["productivity", "notes", "todo", "kanban", "markdown"]},

    {"id": "devtools", "name": "开发工具", "icon": "🛠️", "desc": "开发者工具、CLI 与工程效率",
     "topics": ["developer-tools", "cli", "devops", "git", "testing"]},

    {"id": "system", "name": "系统工具", "icon": "💻", "desc": "操作系统、系统工具与终端",
     "topics": ["linux", "operating-system", "system", "shell", "terminal"]},

    {"id": "life", "name": "生活日常", "icon": "🏠", "desc": "智能家居、健康、理财与生活",
     "topics": ["self-hosted", "home-automation", "health", "finance", "recipes"]},

    {"id": "ai", "name": "AI 应用", "icon": "🤖", "desc": "大模型、智能体与 AI 应用",
     "topics": ["llm", "artificial-intelligence", "ai", "agents", "machine-learning"]},

    {"id": "learn", "name": "学习教育", "icon": "📚", "desc": "教程、课程与学习资源",
     "topics": ["education", "learning", "course", "tutorial"]},

    {"id": "media", "name": "媒体娱乐", "icon": "🎬", "desc": "视频、音乐、直播与游戏",
     "topics": ["video", "music", "media", "streaming", "games"]},

    {"id": "security", "name": "安全隐私", "icon": "🔒", "desc": "安全、隐私与加密工具",
     "topics": ["security", "privacy", "cryptography", "vpn", "password"]},

]


TOKEN = os.environ.get("GITHUB_TOKEN", "")

SLEEP = 1.0 if TOKEN else 2.5

_SEARCH_CALLS = 0


def gh_search(query, per_page=10):
    """一次 Search API 调用，返回 items 列表；遇限流等 60 秒再试一次。

    搜索接口认证额度 30 次/分钟：每攒够 25 次调用歇 60 秒，避免 429。
    """
    global _SEARCH_CALLS
    url = f"{API}?q={urllib.request.quote(query)}&sort=stars&order=desc&per_page={per_page}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "github-trending-dashboard",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"

    for attempt in range(2):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8")).get("items", [])
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "ignore")[:300]
            print(f"  [warn] {e.code} {query}: {body}", file=sys.stderr)
            if attempt == 0:
                time.sleep(60)
                continue
            return []
        except Exception as e:  # 网络抖动等
            print(f"  [warn] {e} {query}", file=sys.stderr)
            time.sleep(5)
            return []
        finally:
            _SEARCH_CALLS += 1
            time.sleep(SLEEP)
            if _SEARCH_CALLS % 25 == 0:
                time.sleep(60)
    return []


def clean(repo):
    return {
        "name": repo.get("name"),
        "full_name": repo.get("full_name"),
        "html_url": repo.get("html_url"),
        "description": repo.get("description") or "",
        "language": repo.get("language"),
        "stars": repo.get("stargazers_count", 0),
        "forks": repo.get("forks_count", 0),
        "issues": repo.get("open_issues_count", 0),
        "created_at": (repo.get("created_at") or "")[:10],
        "pushed_at": (repo.get("pushed_at") or "")[:10],
        "topics": (repo.get("topics") or [])[:5],
        "license": (repo.get("license") or {}).get("spdx_id"),
        "avatar": (repo.get("owner") or {}).get("avatar_url"),
    }


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def save_payload(payload, data_dir):
    """写 data/ 输出，返回一句话说明。

    当天榜单内容和 latest.json 完全一样时，不另存日期文件，index.json 记
    alias（今天 -> 上次日期），页面按 alias 取数。
    """
    date_str = payload["date"]
    cats = payload["categories"]
    prev = load_json(os.path.join(data_dir, "latest.json"))
    prev_cats = prev.get("categories") if isinstance(prev, dict) else None
    prev_date = prev.get("date") if isinstance(prev, dict) else None

    idx = load_json(os.path.join(data_dir, "index.json")) or {}
    dates = idx.get("dates", []) or []
    alias = idx.get("alias", {}) or {}

    if prev_cats is not None and prev_cats == cats and prev_date and prev_date != date_str:
        alias[date_str] = prev_date
        note = f"same as {prev_date}, alias {date_str} -> {prev_date}, no new day file"
    else:
        day_path = os.path.join(data_dir, f"{date_str}.json")
        with open(day_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        alias.pop(date_str, None)
        note = f"wrote {day_path}"

    with open(os.path.join(data_dir, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    if date_str not in dates:
        dates.append(date_str)
    dates.sort()
    out_idx = {"dates": dates}
    if alias:
        out_idx["alias"] = alias
    with open(os.path.join(data_dir, "index.json"), "w", encoding="utf-8") as f:
        json.dump(out_idx, f, ensure_ascii=False, indent=2)
    return note


def translate_one(text):
    """一条英文简介翻成中文；失败返回 ''（下次运行再试）。"""
    params = urllib.parse.urlencode({
        "client": "dict-chrome-ex", "sl": "en", "tl": "zh-CN", "dt": "t", "q": text,
    })
    url = "https://translate.googleapis.com/translate_a/single?" + params
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            zh = "".join(seg[0] for seg in data[0] if seg and seg[0])
            return zh.strip()
        except Exception as e:
            print(f"  [warn] translate failed ({attempt + 1}/3): {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    return ""


def llm_generate_usage(repo, cat_name):
    """给一个项目生成 usage_zh + inspiration_zh，各一句中文短句。

    走 OpenAI 兼容接口（LLM_API_BASE / LLM_API_KEY / LLM_MODEL 三个环境
    变量都配了才调；没配、调失败或返回不合规都返回 None，调用方留空、
    下次运行再试——和 translate_one 失败留空的规矩一样。
    提示词要求模型只按简介、分类、语言和 topics 写，不编造没有的功能。
    """
    base = os.environ.get("LLM_API_BASE", "").rstrip("/")
    key = os.environ.get("LLM_API_KEY", "")
    model = os.environ.get("LLM_MODEL", "")
    if not (base and key and model):
        return None
    prompt = (
        "给下面这个 GitHub 开源项目写两句中文短句，只输出 JSON，不要别的文字。\n"
        f"项目：{repo.get('full_name')}\n"
        f"分类：{cat_name}\n"
        f"语言：{repo.get('language') or '未知'}\n"
        f"英文简介：{repo.get('description') or ''}\n"
        f"中文简介：{repo.get('description_zh') or ''}\n"
        f"标签：{', '.join(repo.get('topics') or [])}\n"
        "usage_zh：一句话，15-35 字，写这个项目可以用在哪里、适合谁用，"
        "要具体、不空泛，只按简介和分类写，不编造没有的功能。\n"
        "inspiration_zh：一句话，15-35 字，写拿这个项目能想到的灵感、"
        "可以做的事（比如能做个什么小工具、什么点子、能往赚钱方向想什么），"
        "要具体、可操作，不写“可以学习”“可以参考”这类空话。\n"
        '格式：{"usage_zh": "...", "inspiration_zh": "..."}'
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
            usage = (gen.get("usage_zh") or "").strip()
            insp = (gen.get("inspiration_zh") or "").strip()
            if usage and insp:
                return {"usage_zh": usage, "inspiration_zh": insp}
            print(f"  [warn] llm empty field for {repo.get('full_name')}",
                  file=sys.stderr)
            return None
        except Exception as e:
            print(f"  [warn] llm generate failed ({attempt + 1}/2) "
                  f"{repo.get('full_name')}: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    return None


def pick(cat, seen, now):
    """给一个分类取前 10 个不重复项目。"""
    d60 = (now - timedelta(days=60)).strftime("%Y-%m-%d")
    d180 = (now - timedelta(days=180)).strftime("%Y-%m-%d")
    d30 = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    pool = {}

    def run(queries):
        for q in queries:
            for item in gh_search(q):
                fn = item.get("full_name")
                if fn and fn not in seen and fn not in pool:
                    pool[fn] = clean(item)
            if len(pool) >= 10:
                break

    if cat["id"] == "all":
        run([f"created:>{d30} stars:>300"])
    else:
        run([f"topic:{t} created:>{d60}" for t in cat["topics"]])
        if len(pool) < 10:
            run([f"topic:{t} created:>{d180}" for t in cat["topics"]])

    top = sorted(pool.values(), key=lambda r: r["stars"], reverse=True)[:10]
    for r in top:
        seen.add(r["full_name"])
    return top


def pick_star(cat):
    """给一个分类取 Star 榜：同分类下不限创建时间、按 stars 排序的前 10。

    总榜的“分类”就是全站，取全站 stars 最高的 10 个。
    Star 榜各分类独立，不跨类去重。
    """
    pool = {}

    def run(queries):
        for q in queries:
            for item in gh_search(q):
                fn = item.get("full_name")
                if fn and fn not in pool:
                    pool[fn] = clean(item)

    if cat["id"] == "all":
        run(["stars:>1000"])
    else:
        run([f"topic:{t}" for t in cat["topics"]])

    return sorted(pool.values(), key=lambda r: r["stars"], reverse=True)[:10]


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(root, "data")
    os.makedirs(data_dir, exist_ok=True)

    # 翻译缓存：{英文原文: 中文}，随 data/ 一起提交进仓库
    cache_path = os.path.join(data_dir, "translations.json")
    cache = {}
    if os.path.exists(cache_path):
        try:
            cache = json.load(open(cache_path, encoding="utf-8"))
        except Exception:
            cache = {}

    now = datetime.now(CST)
    date_str = now.strftime("%Y-%m-%d")

    seen = set()
    cats = []
    for cat in CATEGORIES:
        print(f"[{cat['id']}] fetching...")
        repos = pick(cat, seen, now)
        print(f"[{cat['id']}] got {len(repos)}")
        star_top = pick_star(cat)
        print(f"[{cat['id']}] star top {len(star_top)}")
        cats.append({
            "id": cat["id"], "name": cat["name"], "icon": cat["icon"],
            "desc": cat["desc"], "repos": repos, "star_top": star_top,
        })

    # 翻译缺失的简介（按原文去重，带间隔，失败留空下次再试）
    todo = []
    for c in cats:
        for r in list(c["repos"]) + list(c.get("star_top") or []):
            d = r.get("description") or ""
            if d and d not in cache and d not in todo:
                todo.append(d)
    for d in todo:
        zh = translate_one(d)
        if zh:
            cache[d] = zh
        time.sleep(2)
    if todo:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
        done = sum(1 for d in todo if d in cache)
        print(f"translated {done} / {len(todo)} new descriptions")
    for c in cats:
        for r in list(c["repos"]) + list(c.get("star_top") or []):
            r["description_zh"] = cache.get(r.get("description") or "", "")

    # 用途与灵感：缓存 data/usages.json 按 full_name；缺的才新生成，
    # 生成失败留空、下次再试（和翻译失败的规矩一样）
    usage_path = os.path.join(data_dir, "usages.json")
    usage_cache = {}
    if os.path.exists(usage_path):
        try:
            usage_cache = json.load(open(usage_path, encoding="utf-8"))
        except Exception:
            usage_cache = {}
    todo_u = []
    for c in cats:
        for r in list(c["repos"]) + list(c.get("star_top") or []):
            fn = r.get("full_name")
            if fn and fn not in usage_cache and fn not in [t[0] for t in todo_u]:
                todo_u.append((fn, r, c["name"]))
    for fn, r, cat_name in todo_u:
        gen = llm_generate_usage(r, cat_name)
        if gen:
            usage_cache[fn] = gen
        time.sleep(1)
    if todo_u:
        with open(usage_path, "w", encoding="utf-8") as f:
            json.dump(usage_cache, f, ensure_ascii=False, indent=2)
        done_u = sum(1 for fn, _, _ in todo_u if fn in usage_cache)
        print(f"generated usage/inspiration {done_u} / {len(todo_u)} new repos")
    for c in cats:
        for r in list(c["repos"]) + list(c.get("star_top") or []):
            u = usage_cache.get(r.get("full_name") or "", {}) or {}
            r["usage_zh"] = u.get("usage_zh", "")
            r["inspiration_zh"] = u.get("inspiration_zh", "")

    payload = {
        "date": date_str,
        "fetched_at": now.strftime("%Y-%m-%d %H:%M") + " CST",
        "categories": cats,
    }

    note = save_payload(payload, data_dir)
    print(note)

    total = sum(len(c["repos"]) + len(c.get("star_top") or []) for c in cats)
    print(f"done: {date_str} ({total} repos, {len(cats)} categories)")


if __name__ == "__main__":
    main()
