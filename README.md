# 足球俱乐部指数 2026-27

15 支俱乐部的表现指数、预期指数和等权综合指数。页面是静态文件，用相对路径，可以直接放到 GitHub Pages。

界面是简体中文，队名同时写中文和英文。赛季是 2026-27。页面上的截止日期来自 `data/matches.json`，随每次采集更新。只计入已经踢完的正式比赛，进行中和尚未开赛的不算。比分和价格都在 `data/matches.json`，指数由 `scripts/compute_indices.py` 重算，规则不写死在页面里。

## 本地打开

直接用浏览器打开 `index.html` 即可。数据打在 `data/indices.js` 里，不需要本地服务器。

重新采集和计算：

```bash
python3 scripts/collect_matches.py
python3 scripts/compute_indices.py
python3 scripts/test_rules.py
```

采集脚本会访问 ESPN、Polymarket 和 Kalshi。没有 Polymarket 赛前价时改用 Kalshi；两边都没有或找不到红牌时会标成缺失，不会补一个数。已经收录并且比分没变的比赛会沿用原来的赛前价，避免一次数据源故障把上一份好数据冲掉。如果新采集少了上一份里的比赛，脚本直接退出，不覆盖 `data/matches.json`。

英超校验只锁定 Sky Sports 2026-12-06 积分榜，对应开球早于 2026-12-07 00:00 UTC 的比赛。之后踢完的英超比赛照常计入，不会让本次运行失败。

## 每天自动更新

`.github/workflows/update-indices.yml` 每天 **02:00 UTC（北京时间 10:00）** 跑一次。Actions 页面里也可以手动运行。

这个钟点卡在欧洲比赛日结束之后、北京时间白天之前。欧洲晚上最晚的开球大约 21:00（冬令时约 20:00 UTC），90 分钟大约 22:00 UTC 踢完；淘汰赛加时和点球可能拖到 23:30 UTC，也就是北京时间早上 7:30。10:00 再采集，完场结果通常已经写进 ESPN，当天上午就能看到新指数。再早会漏掉同一晚的晚场。

GitHub 的定时任务只在默认分支上执行，所以这个工作流必须在 `main` 上。它采集、重算、跑规则测试，通过之后才把 `data/matches.json`、`data/indices.json` 和 `data/indices.js` 提交回 `main`。站点仍然由这个仓库的 GitHub Pages 从 `main` 根目录发布，不发到别的地方。

## 发布到 GitHub Pages

1. 在 GitHub 账号 hang-gh 下新建一个公开仓库，把这个目录推上去。`main` 分支的根目录就是网站，不需要 `docs/` 子目录。
2. 打开仓库的 Settings → Pages。
3. Build and deployment 选 Deploy from a branch。
4. Branch 选 `main`，文件夹选 `/ (root)`，保存。
5. 等一两分钟，站点会出现在 `https://hang-gh.github.io/<仓库名>/`。

仓库里已经放了 `.nojekyll`，GitHub Pages 不会用 Jekyll 再处理一遍。页面、样式和数据都用相对路径，项目站和用户站都能开。

不要把站点发到别的托管。这个仓库只准备给 GitHub Pages 用。
