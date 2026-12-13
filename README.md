# pe index

2026-27 赛季英超 20 支球队的表现指数和等权综合指数。页面是静态文件，用相对路径，可以直接放到 GitHub Pages。

名称是 **pe index**。界面是简体中文，队名同时写中文和英文。页面上的截止日期来自 `data/matches.json`，随每次采集更新。表现指数只计入已经踢完的英超比赛，杯赛、欧战和超级杯不计入。进行中和尚未开赛的不算。比分和价格都在 `data/matches.json`，指数由 `scripts/compute_indices.py` 重算，规则不写死在页面里。

成分股是英超官网列出的 2026-27 全部 20 支球队。新升班的是考文垂、伊普斯维奇和赫尔城。上赛季降级、不在指数里的是西汉姆联、伯恩利和狼队。



## 本地打开

直接用浏览器打开 `index.html` 即可。数据打在 `data/indices.js` 里，不需要本地服务器。

排行页每支球队旁边有表现指数的走势缩略图，点开是这支球队的日K。日K在浏览器里用已有的历史点按北京时间收成开高低收，不改指数算法。没有变动的日期不画。每日任务不用另写一份 K 线数据。

`perp.html` 是模拟永续，标的是 20 支球队的表现指数和表现综合指数。成交价和标记价都用最近一次发布的表现指数。没有交易所，没有钱包，没有真实资金。模拟账户保存在浏览器本地。这个页面不参加每日采集，也不改指数算法。

重新采集和计算：

```bash
python3 scripts/collect_matches.py
python3 scripts/compute_indices.py
python3 scripts/test_rules.py
```

采集脚本会访问 ESPN、Polymarket 和 Kalshi。没有 Polymarket 赛前价时改用 Kalshi；两边都没有或找不到红牌时会标成缺失，不会补一个数。已经收录并且比分没变的比赛会沿用原来的赛前价，避免一次数据源故障把上一份好数据冲掉。如果新采集少了上一份里的比赛，脚本直接退出，不覆盖 `data/matches.json`。

英超校验锁定 2026-12-06 赛后的 20 队积分榜，对应开球早于 2026-12-07 00:00 UTC 的比赛。之后踢完的英超比赛照常计入，不会让本次运行失败。

## 每天自动更新

`.github/workflows/update-indices.yml` 每天 **02:00 UTC（北京时间 10:00）** 跑一次。Actions 页面里也可以手动运行。

这个钟点卡在欧洲比赛日结束之后、北京时间白天之前。欧洲晚上最晚的开球大约 21:00（冬令时约 20:00 UTC），90 分钟大约 22:00 UTC 踢完；淘汰赛加时和点球可能拖到 23:30 UTC，也就是北京时间早上 7:30。10:00 再采集，完场结果通常已经写进 ESPN，当天上午就能看到新指数。再早会漏掉同一晚的晚场。

工作流写的是：采集、重算、跑规则测试，通过之后才提交 `data/matches.json`、`data/indices.json` 和 `data/indices.js`。球队 K 线不进这三份文件，页面打开时用 `indices.js` 里的历史现画。

## 发布到 GitHub Pages



如果以后要把 pe index 放到 GitHub Pages：

1. 仓库在 GitHub 账号 hang-gh 下。`main` 分支的根目录就是网站，不需要 `docs/` 子目录。
2. 打开仓库的 Settings → Pages。
3. Build and deployment 选 Deploy from a branch。
4. Branch 选 `main`，文件夹选 `/ (root)`，保存。
5. 等一两分钟，站点会出现在 `https://hang-gh.github.io/soccer-index/`。

仓库里已经放了 `.nojekyll`，GitHub Pages 不会用 Jekyll 再处理一遍。页面、样式和数据都用相对路径，项目站和用户站都能开。
