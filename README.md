# ycust-jwxt

银川科技学院（YCUST）强智科技教务系统的 Agent Skill，提供接口手册与命令行工具（v2）。

## 功能

- **成绩与绩点**：成绩单、加权绩点（自动跨学期重修去重，`--all` 查看原始记录，`--json` 结构化输出）
- **期末出分监控**：`watch-grades` 对比本地快照，自动播报新增出分或成绩变动
- **课表与日历导出**：二维课表（含任课教师/教室/周次），`ics` 一键导出标准 `.ics` 导入手机日历
- **空教室 / 教师 / 班级课表**：`rooms` 实时查空教室（支持按周次、星期、节次、教学楼过滤），`teachertable` / `classtable` 查教师与班级课表
- **教学评价（评教）**：`eval` 查看批次与入口，`eval-auto` 完整评教链路（默认 `--dry-run` 预览，支持防全满分策略、`--save` 保存草稿、`--submit` 正式提交、`--dump` 页面归档）
- **学籍与培养方案**：学籍卡片（敏感字段默认打码）、培养方案完成度、官方「未获得学分」口径、学时统计、教学周历、考试安排
- **多类型选课与抢课**：支持 `ggxxk`（公选）/ `bxxk` / `xxxk` / `bxqjhxk` / `knjxk` / `cxxk` 选课入口

## 安装

```bash
pip install requests
```

将本目录放入 Agent 的 skills 目录，通常为 `/skills/ycust-jwxt/`，然后在扩展面板中启用。

## 使用

首次运行需要提供学号与密码（仅本次会话使用，不写入磁盘）：

```bash
python3 scripts/jw.py login
```

登录后 session 保存在 `.jw_session.txt`，后续命令自动复用，不再需要密码：

```bash
python3 scripts/jw.py grades --gpa                                # 成绩 + 加权绩点
python3 scripts/jw.py watch-grades                                # 期末出分监控
python3 scripts/jw.py timetable                                   # 当前学期课表（含教师/教室/周次）
python3 scripts/jw.py ics                                         # 导出标准 .ics 日历文件
python3 scripts/jw.py rooms --week 10 --day 1 --period 0506 --building A8  # 查空教室
python3 scripts/jw.py teachertable 王天赋                         # 查教师课表
python3 scripts/jw.py eval-auto                                   # 教学评价预览（加 --submit 正式提交）
python3 scripts/jw.py missing                                     # 官方未获得学分
python3 scripts/jw.py xkgrab <轮次ID> --at 12:00:00 --want "课程A,课程B"
```

完整命令见 `python3 scripts/jw.py --help`。

## 说明

抢课前建议先运行 `login` 提前建立 session。12:00 选课高峰时登录接口压力最大，复用 session 可以跳过这一步。

接口清单与字段说明见 [references/api.md](references/api.md)。

## 免责声明

仅供查询本人教务数据使用。请勿用于批量爬取或代他人查询。

## License

MIT
