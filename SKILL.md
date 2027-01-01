---
name: ycust-jwxt
description: 银川科技学院强智科技教务系统（jw.ycust.com/yckjxy_jsxsd）的接口手册与操作脚本。用于查询成绩、绩点、课表、考试安排、学籍信息、培养方案、学分完成度，以及选课抢课。当用户提到 教务系统、教务、查成绩、绩点、课表、抢课、选课、公选课、培养方案、学分、挂科、重修、银川科技学院 等相关话题时使用。
compatibility: 需要 python3 与 requests（pip install requests）。在工作区内运行。
---

# 银川科技学院教务系统（强智 jsxsd）

覆盖 `http://jw.ycust.com/yckjxy_jsxsd/` 的完整接口。**所有路径都相对于这个 base**。

## 装不上/用不了？先跑自检

```bash
python3 /skills/ycust-jwxt/scripts/jw.py doctor
```

会检查 python、requests、工作目录权限、网络连通性、文件完整性，以及最常见的**目录嵌套**错误（`/skills/ycust-jwxt/ycust-jwxt/`）。报错时先看这个输出。

## 首次使用：必须先向用户索取账号密码

**这个 skill 不含任何预置凭据。** 第一次使用时（`/workspace/.jw_session.txt` 不存在或已失效），必须先向用户询问：

> 请提供你的学号与密码

拿到后再执行 `python3 /skills/ycust-jwxt/scripts/jw.py login`，脚本会交互式读取，或用 `-u 学号 -p 密码` 直接传入。

**不要**把密码写进任何文件、环境变量或记忆。session 存在 `/workspace/.jw_session.txt` 后，后续调用会自动复用，不再需要密码。

如果用户拒绝提供密码，只能提示他手动登录后自行截图/复制内容给你，不要尝试绕过。

**工作目录是自适应的**：脚本优先用 `/workspace`，不可写时退回 `$HOME`，也可用环境变量 `WORKSPACE_DIR` 指定。不依赖固定路径。

## 登录方式特殊

用 base64 编码的 `encoded` 参数登录，**不是普通表单**：

```
encoded = base64(学号) + "%%%" + base64(密码)
POST /xk/LoginToXk   body: encoded=...&jzmmid=1
成功标志: 302 跳转到 /framework/xsMain.jsp
```

用 `scripts/jw.py login` 完成，不要手搓。

## 最重要的一条经验：永远先复用 session

12:00 抢课时全校同时涌入，登录接口（要查库验证密码）最先被压垮，浏览器会直接卡死。正确做法：

1. 提前（如 11:40）登录一次，把 `JSESSIONID` 存下来
2. 之后所有请求复用这个 cookie，**完全不碰登录接口**
3. 用 6 字节的 `framework/blankPage.jsp` 保活

`scripts/jw.py` 自动复用 `/workspace/.jw_session.txt`，只在失效时才重新登录。

浏览器抢课的劣势：一次完整选课要发 30+ 请求（登录+框架+菜单+图片+JS+列表），脚本只要 1~2 个。卡死的是浏览器，不是服务器。

## 接口速查表

| 用途 | 方法 | 路径 | 关键参数 |
|---|---|---|---|
| 登录 | POST | `xk/LoginToXk` | `encoded`, `jzmmid=1` |
| 登录态检测 | GET | `framework/xsMain.jsp` | 含"学生个人中心"即有效 |
| 保活 | GET | `framework/blankPage.jsp` | 无（仅 6 字节） |
| 学籍卡片 | GET | `grxx/xsxx` | — |
| 成绩查询页 | GET | `kscj/cjcx_query` | — |
| 成绩列表 | POST | `kscj/cjcx_list` | `kksj=&kcxz=&kcmc=&xsfs=all` |
| 课表 | GET | `xskb/xskb_list.do` | `xnxq01id=2026-2027-1`, `zc=周次` |
| 培养方案 | GET | `pyfa/topyfamx` | — |
| 执行计划 | GET | `pyfa/pyfa_query` | — |
| 选课中心 | GET | `xsxk/xklc_list` | — |
| 选课页 | GET | `xsxk/xsxk_index?jx0502zbid=<id>` | 轮次 id |
| 教学进度 | GET | `xkgl/skjhQuery.do` | — |
| 教学进度明细 | POST | `xkgl/skjhxx` | `xnxqid=2026-2027-1` |
| 考试安排 | GET | `xsks/xsksap_query` | 表单页 |
| 考试安排列表 | POST | `xsks/xsksap_list` | `xnxq01id=&xqlb=` |
| **未获得学分** | POST | `kscj/whdxfcx_list` | `kksj=&kcxz=&kcmc=` |
| 学时 | POST | `kscj/cjcx_list` | 取「总学时」列 |
| 实践环节 | POST | `syjx/findSyYyKc.do` | 空 |
| 预选选课 | POST | `xkgl/xsyxxk` | — |
| 辅修报名 | POST | `fxgl/fxbmxx` | — |

完整字段、响应结构和坑，见 [接口详解](references/api.md)。

## 命令一览

**16 个菜单页每个都有专用命令**，不是靠通用抓取糊过去。

| 命令 | 对应页面 | 说明 |
|---|---|---|
| `doctor` | — | 环境自检 |
| `login` `alive` `keepalive` | — | 登录与保活 |
| `calendar` | 我的桌面/教学周历 | 20 周 + 节假日备注 |
| `xjxx` | 学籍信息管理 | 信息修改申请记录 |
| `info` | 学籍卡片 | 14 字段，身份证默认打码 |
| `grades [--gpa]` | 课程成绩查询 | 成绩 / 加权绩点 |
| `missing` | 未获得学分查询 | 官方口径 |
| `exams` | 考试安排 | |
| `plan` | 执行计划 | 含「是否考试」列 |
| `progress` | 培养方案明细 | 对照完成度 |
| `teaching [学期]` | 教学进度 | 授课计划 |
| `practice` | 实践环节 | 实验预约 |
| `eval` | 教学评价 | 待评/已评 |
| `exchange` | 交流申请 | |
| `notice [公告\|留言]` | 已收公告/留言 | |
| `timetable [学期]` | 学期理论课表 | **星期 × 节次**二维 |
| `labtable [学期]` | 实验课表 | |
| `hours` | — | 学时统计 |
| `society` | 社会考试报名 | 可报名 + 已报名两张表 |
| `preselect` | 学生预选管理 | |
| `minor` | 辅修报名 | |
| `textbook` | 教材账目 | |
| `rounds` / `grab` | 学生选课中心 | 轮次 / 抢课 |
| `page <关键字>` | 兜底 | 上面没覆盖时用 |

## 四件常用事

### 1. 查成绩 / 算绩点

```bash
python3 /skills/ycust-jwxt/scripts/jw.py grades --gpa
```

**必须去重**：同一门课重修会有多条记录（如高等数学Ⅱ：35→45→60）。取绩点最大的那条，否则学分和绩点都会算错。

### 2. 查课表

```bash
python3 /skills/ycust-jwxt/scripts/jw.py timetable 2026-2027-1
```

输出按**星期 × 节次**组织（从 `table#kbtable` 解析：首行 th 是星期一到星期日，每行首个 th 是节次）。

关键点：课表是二维表，**必须保留行列位置**。只抓 `kbcontent` 内容会丢掉「周几第几节」，输出一堆没有位置的课名，等于没用。

同一格多门课用 `-----------------` 分隔，要拆开。

### 2.5 查学时

```bash
python3 /skills/ycust-jwxt/scripts/jw.py hours
```

来自成绩单的「总学时」列，按学期汇总。

注意：实训类课程的「总学时」有时填的是**周数或天数**（如金工实训=1、军事技能训练=3），不是真实课时，这是学校数据本身的问题，不是解析错误。

### 3. 查还差多少学分

两个命令，用途不同：

```bash
python3 /skills/ycust-jwxt/scripts/jw.py missing    # 官方口径，首选
python3 /skills/ycust-jwxt/scripts/jw.py progress   # 自己比对培养方案
```

**`missing` 更好**：直接调 `kscj/whdxfcx_list`，是教务系统自己算的「未获得学分」清单，包含未来学期（如 2027-2028 的毕业实习），能提前规划。

`progress` 是把 `pyfa/topyfamx` 与成绩单按**课程名称**比对（两边课号体系不同，只能按名称）。它作为交叉验证用。

注意 `missing` 返回里同一门课会出现多次（「形势与政策」从大一到毕业共 8 条），按课程名去重后再看。

### 3.5 其他页面

```bash
python3 /skills/ycust-jwxt/scripts/jw.py page          # 列出可查页面
python3 /skills/ycust-jwxt/scripts/jw.py page 公告
python3 /skills/ycust-jwxt/scripts/jw.py page 执行计划
```

覆盖：周历、学籍、实践、评价、交流、执行计划、方案、公告、留言、进度、社会考试、预选、辅修、教材、实验课表、班级课表。

**不要为每个页面单独写命令**——`page <关键字>` 是通用抓取，表格直接输出。只有需要特殊处理（如课表二维、成绩去重）才值得专门实现。

### 4. 抢课

```bash
python3 /skills/ycust-jwxt/scripts/jw.py grab --at 12:00:00 --want "课程A,课程B"
```

按 `--want` 顺序依次提交，命中即停。**选课一经提交不可退改**，优先级必须由用户确认。

凑学分（门数最少）用 `--credit 2.0`，脚本按学分档位贪心组合。

## 抢课的坑

- **别在 12:00 登录**，见上文
- `xsxk/*` 会校验轮次，**未开放时一律返回"非法访问"**，不是 bug
- 轮次 id 从 `xsxk/xklc_list` 用 `comeInXkIndx('xxx')` 提取
- 开放瞬间页面结构未知，先存档 HTML 再决定提交格式
- 提交成功立刻停

## 排查

| 现象 | 原因 |
|---|---|
| 返回"非法访问" | 轮次未开放；或 session 失效 |
| 页面是登录页 | cookie 过期，重新 login |
| 成绩全是 0 绩点 | 那是重修失败旧记录，按最高分去重 |
| 课表空白 | `xnxq01id` 格式错，应为 `2026-2027-1` |

页面编码混杂（`utf-8` / `gbk`），`jw.py` 已处理；自己写代码要逐个尝试解码。

## 选课（2026-10-30 实战验证）

### 完整调用链

```
1. POST /xk/LoginToXk                    allow_redirects=False，302 即成功
2. GET  /xsxk/xklc_view?jx0502zbid=<RID>      轮次公告页，>8000B 为真页面
3. GET  /xsxk/xsxk_index?jx0502zbid=<RID>     ★ 选课上下文，不能省
4. GET  /xsxkkc/comeInGgxxkxk                 选课页，>4000B 为真页面
5. POST /xsxkkc/ggxxkxkOper?kcid=<kcid>&cfbs=
        body: jx0404id=<jid>&xkzy=&trjf=
```

命令：

```bash
jw.py xkresult <轮次ID>                                    # 查已选
jw.py xklist                                               # 从存档读课程
jw.py xkfetch <轮次ID>                                     # 抓课程列表（仅开放期可用）
jw.py xkgrab <轮次ID> --kcid <kcid> --jid <jx0404id>       # 提交（推荐）
```

### 六条铁律

**① 登录必须 `allow_redirects=False`**

只要 302 就是成功。跟随跳到 xsMain 那一步高峰期极易 502，会把成功拖成失败。

**② 第 3 步 `xsxk_index` 不能省**

跳过会报 `{"success":false,"message":"当前账号已在别处登录，请重新登录进入选课！"}`
这**不是真被别人挤下线**，而是缺选课批次上下文。查结果页同样需要它。

**③ 登录后必须一口气跑完**

高峰期 session 存活极短。实测：
- 登录后立刻执行 → 成功
- 登录后隔 30 秒 → 变回 5068B 登录页

**④ 每步独立重试**

```bash
# 错：某步失败导致整轮重来
# 对：login_retry; view_retry; index_retry; submit_retry
```

**⑤ 按返回体积判断真伪**

| 大小 | 是什么 |
|---|---|
| 494B | nginx 502 错误页 |
| 5068B | 登录页（session 失效）|
| 549B | 「当前账号已在别处登录」|
| 9756B | xklc_view 真页面 |
| 3727B | xsxk_index 框架页 |
| 14214B | comeInGgxxkxk 真页面 |
| 31049B | 课程列表 JSON |

**⑥ 课程列表接口有时效**

`/xsxkkc/xsxkGgxxkxk` 有三种表现：

| 状态 | 说明 |
|---|---|
| 返回 `{aaData:[...]}` | 正常，选课开放期 |
| 返回 404 | 接口不可用，过了开放期 |
| 返回 `{"flag1":2,"msgContent":"请先登录系统"}` | 会话状态不对 |

**结论：开放瞬间立刻用 `xkfetch` 存档**，之后用 `xklist` 从存档读。

### 提交参数从哪来

课程列表 JSON 里：

| 字段 | 用途 |
|---|---|
| `jx02id` | **kcid**，提交 URL 参数 |
| `jx0404id` | **jx0404id**，提交 body 参数 |
| `kch` / `kcmc` / `xf` | 课程号 / 名称 / 学分 |
| `xkrs` / `pkrs` / `syrs` | 已选 / 总名额 / 剩余 |

**注意 `kcid` 来自 `jx02id` 字段**，不要和 `jx0404id` 搞混。

### 高峰期实测

| 项目 | 数值 |
|---|---|
| 首页 502 率（12:00-13:00）| ~70% |
| 单次登录成功概率 | ~15% |
| 完整流程所需尝试 | 5~15 次 |
| 平时 502 率 | 0% |

**502 是常态，不是账号问题。** 看到就重试，别怀疑密码。

### 轮次 ID

全校通用，不是个人 ID。来源：
- 浏览器地址栏 `jx0502zbid=<ID>`
- `xklc_view` 页面里的「进入选课」链接

`xklc_list` 未开放时只有「未查询到数据」，此时从浏览器拿 ID。

---

## v2 新增能力速查

| 命令 | 用途 | 示例 |
|---|---|---|
| `watch-grades [--term X] [--json]` | 期末出分监控（自动对比 `.jw_grades_snapshot.json` 播报新增/变动） | `jw.py watch-grades` |
| `ics [学期] [--out FILE]` | 结合教学周历第 1 周开学日导出 `.ics` 标准日历 | `jw.py ics --out term.ics` |
| `rooms [--week W] [--day 1-7] [--period 0506] [--building A8]` | 实时查询全校空教室（基于 `/kbcx/kbxx_classroom_ifr`） | `jw.py rooms --week 10 --day 1 --building A8` |
| `teachertable <教师名> [--term X]` | 查询指定教师课表 | `jw.py teachertable 王天赋` |
| `classtable <班级关键字> [--term X]` | 查询指定行政班课表 | `jw.py classtable 电气` |
| `eval-auto [--mode high\|perfect] [--comment 文案] [--save\|--submit] [--dump]` | 强智教学评价完整链路（默认 `--dry-run` 安全预览，`high` 模式最后一项选次高分规避全满分拦截） | `jw.py eval-auto --dump` |

### v2 修复项

- **自动识别当前学期**：`timetable`、`ics`、`teaching`、`exams`、`rooms` 不再硬编码学期，自动从教务系统 `<option selected>` 获取。
- **跨学期重修去重**：`grades` 默认按课程代码跨学期去重取最高绩点（保留 `--all` 查看原始全部记录、`--json` 结构化输出）。
- **课表解析任课教师**：`timetable` 优先解析隐藏的 `class="kbcontent"`，同步展示任课教师、教室、周次与课程属性。
- **真实子接口接通**：`practice`（`/syjx/findSyYyKc.do`）、`preselect`（`/xkgl/xsyxxk`）、`minor`（`/fxgl/fxbmxx`）改用真实 POST 子接口查询。
- **多类型选课**：`xkfetch` / `xkgrab` / `grab` 支持 `--xk-type`（`ggxxk` / `bxxk` / `xxxk` / `bxqjhxk` / `knjxk` / `cxxk`），修复 `grab` 透传 `--kcid` / `--jid` 的问题。
