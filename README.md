# 足球俱乐部指数 2026-27

15 支俱乐部的表现指数、预期指数和等权综合指数。页面是静态文件，用相对路径，可以直接放到 GitHub Pages。

界面是简体中文，队名同时写中文和英文。赛季是 2026-27，这一期算到北京时间 2026-12-12 已经踢完的比赛。比分和价格都在 `data/matches.json`，指数由 `scripts/compute_indices.py` 重算，规则不写死在页面里。

## 本地打开

直接用浏览器打开 `index.html` 即可。数据打在 `data/indices.js` 里，不需要本地服务器。

重新采集和计算：

```bash
python3 scripts/collect_matches.py
python3 scripts/compute_indices.py
python3 scripts/test_rules.py
```

采集脚本会访问 ESPN、Polymarket 和 Kalshi。没有 Polymarket 赛前价时改用 Kalshi；两边都没有或找不到红牌时会标成缺失，不会补一个数。

## 发布到 GitHub Pages

1. 在 GitHub 账号 hang-gh 下新建一个公开仓库，把这个目录推上去。`main` 分支的根目录就是网站，不需要 `docs/` 子目录。
2. 打开仓库的 Settings → Pages。
3. Build and deployment 选 Deploy from a branch。
4. Branch 选 `main`，文件夹选 `/ (root)`，保存。
5. 等一两分钟，站点会出现在 `https://hang-gh.github.io/<仓库名>/`。

仓库里已经放了 `.nojekyll`，GitHub Pages 不会用 Jekyll 再处理一遍。页面、样式和数据都用相对路径，项目站和用户站都能开。

不要把站点发到别的托管。这个仓库只准备给 GitHub Pages 用。
