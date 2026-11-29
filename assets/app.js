/* GitHub 热门项目日报：读 data/index.json 拿日期清单，读 data/<日期>.json 渲染。
   另有两个新栏目：Awesome 清单（data/awesome.json）与免费 API
   （data/public-apis.json），每天随工作流同步更新。 */

(function () {
  var dateSelect = document.getElementById('dateSelect');
  var searchInput = document.getElementById('search');
  var tabsEl = document.getElementById('tabs');
  var gridEl = document.getElementById('grid');
  var emptyEl = document.getElementById('empty');
  var catTitle = document.getElementById('catTitle');
  var catDesc = document.getElementById('catDesc');
  var updatedEl = document.getElementById('updated');

  var current = null;      // 当天数据
  var activeCat = 'all';   // 当前分类
  var idxData = null;      // index.json 内容（含 alias：某天和上次榜单一样时指向上次文件）

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function fmt(n) { return n >= 1000 ? (n / 1000).toFixed(1).replace(/\.0$/, '') + 'k' : String(n); }

  function renderTabs() {
    tabsEl.innerHTML = '';
    current.categories.forEach(function (c) {
      var b = document.createElement('button');
      b.textContent = c.icon + ' ' + c.name;
      if (c.id === activeCat) b.className = 'active';
      b.onclick = function () { activeCat = c.id; render(); };
      tabsEl.appendChild(b);
    });
  }

  function matchQ(r, q) {
    if (!q) return true;
    return (r.full_name + ' ' + (r.description || '') + ' ' + (r.description_zh || '') + ' ' + (r.usage_zh || '') + ' ' + (r.inspiration_zh || '') + ' ' + (r.language || '')).toLowerCase().indexOf(q) !== -1;
  }

  function cardEl(r, rank) {
    var card = document.createElement('div');
    card.className = 'card';
    var topics = (r.topics || []).map(function (t) { return '<span>' + esc(t) + '</span>'; }).join('');
    var zh = r.description_zh || '';
    var en = r.description || '';
    var descHtml = '<div class="desc">' + esc(zh || en || '（暂无简介）') + '</div>' +
      ((zh && en && zh !== en) ? '<div style="font-size:12px;color:var(--muted);margin-top:2px">' + esc(en) + '</div>' : '');
    // 用途与灵感：老日期数据没有这两个字段时整行不显示，不留空行
    var extraHtml = (r.usage_zh ? '<div class="usage">用途：' + esc(r.usage_zh) + '</div>' : '') +
      (r.inspiration_zh ? '<div class="usage">灵感：' + esc(r.inspiration_zh) + '</div>' : '');
    card.innerHTML =
      '<div class="rank">#' + rank + ' · 创建于 ' + esc(r.created_at) + '</div>' +
      '<h3><a href="' + esc(r.html_url) + '" target="_blank" rel="noopener">' + esc(r.full_name) + '</a></h3>' +
      descHtml +
      extraHtml +
      '<div class="topics">' + topics + '</div>' +
      '<div class="meta">' +
        '<span class="star">★ ' + fmt(r.stars) + '</span>' +
        '<span>⑂ ' + fmt(r.forks) + ' forks</span>' +
        (r.language ? '<span class="lang">' + esc(r.language) + '</span>' : '') +
        '<span>最近更新 ' + esc(r.pushed_at) + '</span>' +
        (r.license ? '<span>' + esc(r.license) + '</span>' : '') +
      '</div>';
    return card;
  }

  function render() {
    if (!current) return;  // 数据还没加载完时不渲染（切回热门视图时也不报错）
    var cat = null;
    current.categories.forEach(function (c) { if (c.id === activeCat) cat = c; });
    if (!cat) { cat = current.categories[0]; activeCat = cat.id; }
    renderTabs();
    catTitle.textContent = cat.icon + ' ' + cat.name;
    catDesc.textContent = cat.desc + ' · 共 ' + cat.repos.length + ' 个';

    var q = searchInput.value.trim().toLowerCase();

    // 热榜：原样渲染，不动
    var list = cat.repos.filter(function (r) { return matchQ(r, q); });
    gridEl.innerHTML = '';
    list.forEach(function (r, i) { gridEl.appendChild(cardEl(r, i + 1)); });

    // Star 榜：同分类下 Star 最多的 10 个（不限创建时间），在热榜下方单独一段。
    // 老数据没有 star_top 时整段隐藏。
    var starHeadEl = document.getElementById('starHead');
    var starGridEl = document.getElementById('starGrid');
    var starDescEl = document.getElementById('starDesc');
    var starList = (cat.star_top || []).filter(function (r) { return matchQ(r, q); });
    if (starList.length) {
      starHeadEl.style.display = 'block';
      starDescEl.textContent = '本类 Star 最多的 ' + (cat.star_top || []).length + ' 个 · 不限创建时间 · 按 Star 从多到少排';
      starGridEl.innerHTML = '';
      starList.forEach(function (r, i) { starGridEl.appendChild(cardEl(r, i + 1)); });
    } else {
      starHeadEl.style.display = 'none';
      starGridEl.innerHTML = '';
    }

    emptyEl.style.display = (list.length || starList.length) ? 'none' : 'block';
  }

  function fileFor(date) {
    // 某天榜单和上次完全一样时，index.json 里有 alias 指向上一份文件
    return (idxData && idxData.alias && idxData.alias[date]) || date;
  }

  function loadDate(date) {
    return fetch('data/' + fileFor(date) + '.json').then(function (resp) {
      if (!resp.ok) throw new Error('no data for ' + date);
      return resp.json();
    }).then(function (data) {
      current = data;
      updatedEl.textContent = '数据更新于 ' + data.fetched_at + ' · ' + data.date;
      if (current.categories.every(function (c) { return c.id !== activeCat; })) activeCat = 'all';
      render();
    });
  }

  /* ---------- 新栏目：Awesome 清单 / 免费 API ---------- */

  var viewSwitchEl = document.getElementById('viewSwitch');
  var trendingControlsEl = document.getElementById('trendingControls');
  var listControlsEl = document.getElementById('listControls');
  var mainNavEl = document.getElementById('mainNav');
  var trendingViewEl = document.getElementById('trendingView');
  var listViewEl = document.getElementById('listView');
  var listTitleEl = document.getElementById('listTitle');
  var listDescEl = document.getElementById('listDesc');
  var listGroupsEl = document.getElementById('listGroups');
  var listEmptyEl = document.getElementById('listEmpty');
  var listCatSelect = document.getElementById('listCatSelect');
  var listSearchInput = document.getElementById('listSearch');
  var listUpdatedEl = document.getElementById('listUpdated');

  var currentView = 'trending';  // trending | awesome | apis
  var awesomeData = null;        // data/awesome.json 内容
  var apisData = null;           // data/public-apis.json 内容
  var listCat = 'all';           // 当前清单分类（英文原名）
  var GROUP_CAP = 8;             // “全部”浏览时每分类先显示的条数

  var VIEW_META = {
    awesome: {
      title: '📚 Awesome 清单',
      desc: '清单的清单：各主题精选资源合集，点卡片标题直达对应的 awesome 清单。配有中文名、中文介绍与用途说明，每天随源清单同步更新。',
      file: 'data/awesome.json',
      zhFile: 'data/awesome_zh.json'
    },
    apis: {
      title: '🔌 免费 API',
      desc: '公开免费 API 大全：徽章说明是否需要 Key、是否支持 HTTPS 与跨域。配有中文名、中文介绍与用途说明，每天随源清单同步更新。',
      file: 'data/public-apis.json',
      zhFile: 'data/public_apis_zh.json'
    }
  };

  function listData() {
    return currentView === 'awesome' ? awesomeData : apisData;
  }

  function authBadge(auth) {
    if (auth === 'No') return '<span class="badge free">免费 · 无需 Key</span>';
    if (auth === 'apiKey') return '<span class="badge key">需 API Key</span>';
    if (auth === 'OAuth') return '<span class="badge oauth">OAuth</span>';
    return '<span class="badge mut">' + esc(auth || '未知') + '</span>';
  }

  function flagBadge(label, v) {
    if (v === 'Yes') return '<span class="badge ok">' + label + ' ✓</span>';
    if (v === 'No') return '<span class="badge bad">' + label + ' ✗</span>';
    return '<span class="badge mut">' + label + ' ?</span>';
  }

  function awesomeCardEl(it) {
    var card = document.createElement('div');
    card.className = 'card';
    var where = esc(it.category_zh || it.category) +
      (it.subcategory ? ' / ' + esc(it.subcategory) : '');
    // 中文名优先；有中文名时英文原名小字附注；中文介绍缺失时用英文原文
    var title = it.name_zh || it.name;
    var enName = (it.name_zh && it.name_zh !== it.name)
      ? '<div style="font-size:12px;color:var(--muted);margin-top:2px">' + esc(it.name) + '</div>' : '';
    var desc = it.desc_zh || it.description || '';
    card.innerHTML =
      '<h3><a href="' + esc(it.url) + '" target="_blank" rel="noopener">' + esc(title) + '</a></h3>' +
      enName +
      '<div class="desc">' + esc(desc || '（暂无简介）') + '</div>' +
      // 用途缺失时整行不显示，不留空行
      (it.usage_zh ? '<div class="usage">用途：' + esc(it.usage_zh) + '</div>' : '') +
      '<div class="meta"><span>📚 ' + where + '</span></div>';
    return card;
  }

  function apiCardEl(it) {
    var card = document.createElement('div');
    card.className = 'card';
    var title = it.name_zh || it.name;
    var enName = (it.name_zh && it.name_zh !== it.name)
      ? '<div style="font-size:12px;color:var(--muted);margin-top:2px">' + esc(it.name) + '</div>' : '';
    var desc = it.desc_zh || it.description || '';
    card.innerHTML =
      '<h3><a href="' + esc(it.url) + '" target="_blank" rel="noopener">' + esc(title) + '</a></h3>' +
      enName +
      '<div class="desc">' + esc(desc || '（暂无简介）') + '</div>' +
      (it.usage_zh ? '<div class="usage">用途：' + esc(it.usage_zh) + '</div>' : '') +
      '<div class="badges">' + authBadge(it.auth) +
        flagBadge('HTTPS', it.https) + flagBadge('CORS', it.cors) + '</div>' +
      '<div class="meta"><span>🔌 ' + esc(it.category_zh || it.category) + '</span></div>';
    return card;
  }

  function listCardEl(it) {
    return currentView === 'awesome' ? awesomeCardEl(it) : apiCardEl(it);
  }

  function matchList(it, q) {
    if (!q) return true;
    var hay = (it.name + ' ' + (it.name_zh || '') + ' ' +
      (it.description || '') + ' ' + (it.desc_zh || '') + ' ' +
      (it.usage_zh || '') + ' ' +
      it.category + ' ' + (it.category_zh || '') + ' ' +
      (it.subcategory || '')).toLowerCase();
    return hay.indexOf(q) !== -1;
  }

  function groupBlock(catName, catNameZh, items, total) {
    var head = document.createElement('div');
    head.className = 'sec-head';
    head.style.marginTop = listGroupsEl.childNodes.length ? '' : '6px';
    head.innerHTML = '<h2>' + esc(catNameZh || catName) + '</h2>' +
      '<p>' + esc(catName) + ' · 共 ' + total + ' 条</p>';
    listGroupsEl.appendChild(head);
    var grid = document.createElement('div');
    grid.className = 'grid';
    items.forEach(function (it) { grid.appendChild(listCardEl(it)); });
    listGroupsEl.appendChild(grid);
    if (total > items.length) {
      var more = document.createElement('button');
      more.className = 'more-link';
      more.textContent = '查看全部 ' + total + ' 条 →';
      more.onclick = function () {
        listCat = catName;
        listCatSelect.value = catName;
        renderList();
        window.scrollTo(0, 0);
      };
      listGroupsEl.appendChild(more);
    }
  }

  function renderList() {
    var data = listData();
    if (!data) return;
    var q = listSearchInput.value.trim().toLowerCase();
    listGroupsEl.innerHTML = '';
    var shown = 0;

    if (listCat === 'all' && !q) {
      // 全部浏览：按大类分组，每类先显示前 GROUP_CAP 条
      data.categories.forEach(function (c) {
        var items = data.items.filter(function (it) { return it.category === c.name; });
        if (!items.length) return;
        shown += items.length;
        groupBlock(c.name, c.name_zh, items.slice(0, GROUP_CAP), items.length);
      });
      listDescEl.textContent = VIEW_META[currentView].desc + ' · 共 ' + data.count + ' 条 · ' + data.categories.length + ' 个分类';
    } else {
      var list = data.items.filter(function (it) {
        if (listCat !== 'all' && it.category !== listCat) return false;
        return matchList(it, q);
      });
      shown = list.length;
      if (listCat === 'all') {
        listDescEl.textContent = '搜索“' + listSearchInput.value.trim() + '” · 共 ' + list.length + ' 条';
      } else {
        var c = null;
        data.categories.forEach(function (x) { if (x.name === listCat) c = x; });
        listDescEl.textContent = (c ? c.name_zh + '（' + c.name + '）' : listCat) +
          ' · 共 ' + list.length + ' 条' + (q ? ' · 搜索“' + listSearchInput.value.trim() + '”' : '');
      }
      var grid = document.createElement('div');
      grid.className = 'grid';
      list.forEach(function (it) { grid.appendChild(listCardEl(it)); });
      listGroupsEl.appendChild(grid);
    }

    listEmptyEl.style.display = shown ? 'none' : 'block';
  }

  function fillListCats() {
    var data = listData();
    if (!data) return;
    listCatSelect.innerHTML = '';
    var all = document.createElement('option');
    all.value = 'all';
    all.textContent = '全部（' + data.count + ' 条）';
    listCatSelect.appendChild(all);
    data.categories.forEach(function (c) {
      var o = document.createElement('option');
      o.value = c.name;
      o.textContent = c.name_zh + '（' + c.count + '）';
      listCatSelect.appendChild(o);
    });
    if (!data.categories.some(function (c) { return c.name === listCat; })) listCat = 'all';
    listCatSelect.value = listCat;
  }

  function loadListData() {
    var data = listData();
    if (data) {
      fillListCats();
      renderList();
      return;
    }
    var view = currentView;
    var file = VIEW_META[view].file;
    var zhFile = VIEW_META[view].zhFile;
    // 清单数据与中文缓存一起拉；中文缓存缺失（如老部署）时不报错，
    // 卡片自动回落到英文原名/英文简介、无用途行
    Promise.all([
      fetch(file).then(function (resp) {
        if (!resp.ok) throw new Error('no data ' + file);
        return resp.json();
      }),
      fetch(zhFile).then(function (resp) {
        return resp.ok ? resp.json() : {};
      }).catch(function () { return {}; })
    ]).then(function (pair) {
      var data = pair[0];
      var zh = pair[1] || {};
      data.items.forEach(function (it) {
        var z = zh[it.url] || {};
        it.name_zh = z.name_zh || '';
        it.desc_zh = z.desc_zh || '';
        it.usage_zh = z.usage_zh || '';
      });
      if (view === 'awesome') awesomeData = data; else apisData = data;
      listUpdatedEl.textContent = '数据更新于 ' + data.fetched_at + ' · 共 ' + data.count + ' 条';
      fillListCats();
      renderList();
    }).catch(function () {
      listGroupsEl.innerHTML = '';
      listEmptyEl.style.display = 'block';
      listEmptyEl.textContent = '数据还没生成，稍后再来看看。';
    });
  }

  function setView(v) {
    currentView = v;
    var btns = viewSwitchEl.querySelectorAll('button');
    for (var i = 0; i < btns.length; i++) {
      btns[i].className = btns[i].getAttribute('data-view') === v ? 'active' : '';
    }
    var trending = v === 'trending';
    trendingControlsEl.style.display = trending ? 'flex' : 'none';
    listControlsEl.style.display = trending ? 'none' : 'flex';
    mainNavEl.style.display = trending ? 'block' : 'none';
    trendingViewEl.style.display = trending ? 'block' : 'none';
    listViewEl.style.display = trending ? 'none' : 'block';
    if (trending) {
      render();
      return;
    }
    listTitleEl.textContent = VIEW_META[v].title;
    listDescEl.textContent = VIEW_META[v].desc;
    listCat = 'all';
    listSearchInput.value = '';
    loadListData();
  }

  viewSwitchEl.querySelectorAll('button').forEach(function (b) {
    b.addEventListener('click', function () { setView(b.getAttribute('data-view')); });
  });
  listCatSelect.addEventListener('change', function () {
    listCat = listCatSelect.value;
    renderList();
  });
  listSearchInput.addEventListener('input', renderList);

  /* ---------- 热门日报初始化（原样不动） ---------- */

  fetch('data/index.json').then(function (resp) { return resp.json(); }).then(function (idx) {
    idxData = idx;
    var dates = idx.dates || [];
    if (!dates.length) throw new Error('no dates');
    dates.slice().reverse().forEach(function (d) {
      var o = document.createElement('option');
      o.value = d; o.textContent = d;
      dateSelect.appendChild(o);
    });
    dateSelect.value = dates[dates.length - 1];
    dateSelect.onchange = function () { loadDate(dateSelect.value); };
    return loadDate(dateSelect.value);
  }).catch(function () {
    // index.json 不可用时直接读 latest.json
    fetch('data/latest.json').then(function (resp) { return resp.json(); }).then(function (data) {
      current = data;
      updatedEl.textContent = '数据更新于 ' + data.fetched_at + ' · ' + data.date;
      render();
    }).catch(function () {
      gridEl.innerHTML = '';
      emptyEl.style.display = 'block';
      emptyEl.textContent = '数据还没生成，稍后再来看看。';
    });
  });

  searchInput.addEventListener('input', render);
})();
