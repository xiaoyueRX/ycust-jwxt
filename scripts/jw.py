#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""银川科技学院强智教务系统 CLI (v2)

用法:
  jw.py doctor                                 环境自检
  jw.py login [-u 学号 -p 密码]                 登录并保存 session
  jw.py alive / keepalive                      检查会话 / 6字节保活
  jw.py info [--raw]                           学籍卡片（敏感字段默认打码）
  jw.py grades [--gpa] [--term X] [--all]      成绩单 / 加权绩点（自动跨学期重修去重）
  jw.py watch-grades [--term X] [--json]       期末出分监控（对比本地快照报新增）
  jw.py timetable [学期]                       课表（含任课教师/教室/周次）
  jw.py ics [学期] [--out FILE]                导出标准 .ics 日历文件（结合教学周历）
  jw.py rooms [--week W] [--day D] [--period P] [--building A8]  查空教室
  jw.py teachertable <教师名> [--term X]       查教师课表
  jw.py classtable <班级关键字> [--term X]     查班级课表
  jw.py exams [学期|all]                       考试安排
  jw.py eval                                   教学评价批次与入口查看
  jw.py eval-auto [--mode high|perfect] [--comment 文案] [--save|--submit] [--dump]
  jw.py progress / missing / hours             培养方案完成度 / 官方未获学分 / 学时统计
  jw.py calendar / plan / teaching             教学周历 / 执行计划 / 授课计划
  jw.py society / textbook / notice / practice / labtable / preselect / minor / xjxx / exchange
  jw.py rounds / xklist / xkfetch / xkresult / xkgrab [--xk-type ggxxk]
"""
import sys, os, re, time, json, base64, html, argparse, glob
from datetime import datetime, date, timedelta
from collections import defaultdict
from urllib.parse import urljoin

try:
    import requests
except ImportError:
    sys.stderr.write("""
  ❌ 缺少依赖 requests

  请先安装：
      pip install requests

  如果 pip 不可用，可以试：
      python3 -m pip install --user requests
      pip3 install requests

  装好后重新运行本命令。
""")
    sys.exit(2)

BASE = "http://jw.ycust.com/yckjxy_jsxsd"

# 银川科技学院标准节次时间表（用于 .ics 导出）
# 3-4 节按教学楼错峰：A1-A6 课间 20 分钟 (10:00-11:40)；A7/A8/A9/J1/J2 课间 30 分钟 (10:10-11:50)
PERIOD_TIMES = {
    "0102": ("08:00", "09:40"),
    "0304": ("10:00", "11:40"),
    "0506": ("14:00", "15:40"),
    "0708": ("16:00", "17:40"),
    "0910": ("19:00", "20:40"),
}


def get_period_time(pcode, room=""):
    if pcode == "0304" and re.match(r"^(?:A[789]|J[12])", (room or "").strip(), re.I):
        return ("10:10", "11:50")
    return PERIOD_TIMES.get(pcode, ("08:00", "09:40"))
PERIOD_INDEX_MAP = {
    "1": "0102", "2": "0304", "3": "0506", "4": "0708", "5": "0910",
    "0102": "0102", "0304": "0304", "0506": "0506", "0708": "0708", "0910": "0910",
}

# 选课类型映射（强智标准路径）
XK_TYPES = {
    "ggxxk":   ("/xsxkkc/comeInGgxxkxk", "/xsxkkc/xsxkGgxxkxk", "/xsxkkc/ggxxkxkOper"),
    "bxxk":    ("/xsxkkc/comeInBxxk",    "/xsxkkc/xsxkBxxk",    "/xsxkkc/bxxkOper"),
    "xxxk":    ("/xsxkkc/comeInXxxk",    "/xsxkkc/xsxkXxxk",    "/xsxkkc/xxxkOper"),
    "bxqjhxk": ("/xsxkkc/comeInBxqjhxk", "/xsxkkc/xsxkBxqjhxk", "/xsxkkc/bxqjhxkOper"),
    "knjxk":   ("/xsxkkc/comeInKnjxk",   "/xsxkkc/xsxkKnjxk",   "/xsxkkc/knjxkOper"),
    "cxxk":    ("/xsxkkc/comeInCxxk",    "/xsxkkc/xsxkCxxk",    "/xsxkkc/cxxkOper"),
}


def _workdir():
    for d in (os.environ.get("WORKSPACE_DIR"), "/workspace", os.path.expanduser("~")):
        if d and os.path.isdir(d) and os.access(d, os.W_OK):
            return d
    return os.path.dirname(os.path.abspath(__file__))


RAW = False
WD = _workdir()
CK = os.path.join(WD, ".jw_session.txt")
SNAP_FILE = os.path.join(WD, ".jw_grades_snapshot.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
CRED_FILE = os.path.join(WD, ".jw_cred_disabled")
_CACHED_TERM = None
G_S = None


# ---------------- 基础设施 ----------------

def dec(r):
    for e in ("utf-8", "gbk", "gb18030"):
        try:
            return r.content.decode(e)
        except Exception:
            pass
    return r.content.decode("utf-8", "ignore")


def strip(t):
    t = re.sub(r"<script.*?</script>", "", t, flags=re.S | re.I)
    t = re.sub(r"<style.*?</style>", "", t, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", "\x01", t)
    t = html.unescape(t).replace("\xa0", " ")
    return re.sub(r"[ \t\r]+", " ", t)


def clean_cell(x):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", x)).replace("\xa0", " ")).strip()


def newsess():
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9",
                      "Connection": "keep-alive"})
    return s


def save_ck(s):
    with open(CK, "w", encoding="utf-8") as f:
        for c in s.cookies:
            f.write(f"{c.name}\t{c.value}\n")


def load_ck(s):
    try:
        for line in open(CK, encoding="utf-8"):
            p = line.strip().split("\t")
            if len(p) >= 2:
                s.cookies.set(p[0], p[1], domain="jw.ycust.com", path="/")
        return True
    except Exception:
        return False


def logged_in(s, tries=3):
    """检查登录态。高峰期单次请求容易超时，重试几次再判定"""
    for i in range(tries):
        try:
            r = s.get(BASE + "/framework/xsMain.jsp", timeout=20)
            t = dec(r)
            if "学生个人中心" in t:
                return True
            if "用户登录" in t or len(t) < 6000:
                return False
        except Exception:
            pass
        if i < tries - 1:
            time.sleep(1)
    return False


def ask_credentials(user=None, pwd=None):
    """首次使用必须由用户提供账号密码。不接受任何硬编码/环境变量兜底。"""
    if not user or not pwd:
        print()
        print("=" * 46)
        print("  银川科技学院教务系统 — 需要登录")
        print("=" * 46)
        print("  请提供你的学号与密码（仅本次会话使用，不写入磁盘）")
        print()
        try:
            if not user:
                user = input("  学号: ").strip()
            if not pwd:
                try:
                    import getpass
                    if sys.stdin.isatty():
                        pwd = getpass.getpass("  密码: ").strip()
                    else:
                        pwd = input("  密码: ").strip()
                except Exception:
                    pwd = input("  密码: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消")
            return None, None
    if not user or not pwd:
        return None, None
    return user, pwd


def check_net():
    """登录前先探一次网络，避免把网络问题报成密码错误"""
    try:
        requests.get(BASE + "/", timeout=8)
        return True
    except requests.exceptions.ConnectTimeout:
        print("\n❌ 连接教务系统超时。可能原因：")
        print("   · 当前网络不通（校园网/VPN 未连接）")
        print("   · 教务系统维护中")
        print("   请确认能打开 http://jw.ycust.com/yckjxy_jsxsd/")
        return False
    except requests.exceptions.ConnectionError:
        print("\n❌ 无法连接教务系统 jw.ycust.com。请检查网络。")
        return False
    except Exception as e:
        print(f"\n❌ 网络异常：{type(e).__name__}")
        return False


def do_login(s, user=None, pwd=None, tries=15, quiet=False):
    """登录。allow_redirects=False 只要拿到 302 即视为成功。"""
    user, pwd = ask_credentials(user, pwd)
    if not user or not pwd:
        print("❌ 未提供凭据，无法登录")
        return False
    enc = (base64.b64encode(user.encode()).decode() + "%%%" +
           base64.b64encode(pwd.encode()).decode())
    try:
        s.get(BASE + "/", timeout=8)
    except Exception:
        pass

    for attempt in range(tries):
        try:
            r = s.post(BASE + "/xk/LoginToXk",
                       data={"encoded": enc, "jzmmid": "1"},
                       headers={"Referer": BASE + "/"},
                       allow_redirects=False, timeout=15)
            if r.status_code == 302:
                loc = r.headers.get("Location", "")
                if "xsMain" in loc or loc.count("/") > 0:
                    save_ck(s)
                    globals()["_CUR_UID"] = user
                    if attempt and not quiet:
                        print(f"  （第 {attempt+1} 次尝试成功）")
                    return True
        except Exception:
            pass
        time.sleep(0.8)
    return False


def ensure(s):
    if load_ck(s) and logged_in(s):
        return True
    return do_login(s)


def keepalive(s):
    try:
        return s.get(BASE + "/framework/blankPage.jsp", timeout=8).status_code == 200
    except Exception:
        return False


def detect_current_term(s):
    """动态识别教务系统当前默认学年学期（避免硬编码过时）"""
    global _CACHED_TERM
    if _CACHED_TERM:
        return _CACHED_TERM
    for path in ("/xskb/xskb_list.do", "/jxzl/jxzl_query", "/xsks/xsksap_query"):
        try:
            t = dec(s.get(BASE + path, timeout=15))
            for m in re.finditer(
                r'<option[^>]*selected[^>]*value=["\'](\d{4}-\d{4}-\d)["\']'
                r'|<option[^>]*value=["\'](\d{4}-\d{4}-\d)["\'][^>]*selected',
                t, re.I
            ):
                val = m.group(1) or m.group(2)
                if val:
                    _CACHED_TERM = val
                    return val
        except Exception:
            pass
    # 兜底按当前自然年推算
    now = datetime.now()
    if now.month >= 8:
        _CACHED_TERM = f"{now.year}-{now.year+1}-1"
    elif now.month >= 2:
        _CACHED_TERM = f"{now.year-1}-{now.year}-2"
    else:
        _CACHED_TERM = f"{now.year-1}-{now.year}-1"
    return _CACHED_TERM


def s_get(url, timeout=30):
    return dec(G_S.get(BASE + url, timeout=timeout))


def s_post(url, data, timeout=30):
    return dec(G_S.post(BASE + url, data=data or {}, timeout=timeout))


# ---------------- 表格与成绩解析 ----------------

def align_grade_row(cs):
    """把一行成绩单元格从右往左对齐成 dict，失败返回 None"""
    if not cs or not cs[0].isdigit() or len(cs) < 9:
        return None
    if len(cs) >= 11:
        mod, attr, exam = cs[-1], cs[-2], cs[-3]
        gpa, hours, credit = cs[-4], cs[-5], cs[-6]
        head = cs[:-6]
    else:
        mod = cs[-1] if len(cs) >= 10 else ""
        attr = cs[-2] if len(cs) >= 10 else ""
        exam, gpa, hours, credit = "", cs[-3], cs[-4], cs[-5]
        head = cs[:-5]
    if len(head) < 5:
        return None
    return {"term": head[1], "code": head[2], "name": head[3],
            "score": head[4], "credit": credit, "hours": hours,
            "gpa": gpa, "exam": exam, "attr": attr, "mod": mod}


def fetch_grades(s, term=None, dedup="cross_term"):
    """拉取成绩列表。dedup: 'cross_term'(按课号跨学期去重) | 'same_term' | 'none'"""
    data = {"kksj": term or "", "kcxz": "", "kcmc": "", "xsfs": "all"}
    r = s.post(BASE + "/kscj/cjcx_list", data=data, timeout=25)
    t = dec(r)
    recs = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
        cs = [re.sub(r"\s+", " ", strip(x)).strip()
              for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
        cs = [c for c in cs if c]
        if cs and cs[0].isdigit():
            r_ = align_grade_row(cs)
            if r_:
                recs.append(r_)
    if dedup == "none":
        return recs, recs

    best = {}
    for r_ in recs:
        # 跨学期重修按 code 去重（同一课号不同学期重修只保留最高绩点）
        # 形势与政策等分学期课程若课号相同但属于每学期独立修读，通常课号带序号；
        # 若同课号同分数且非重修，为防误删，仅当存在低分/挂科或完全同课号时合并
        k = r_["code"] if dedup == "cross_term" else (r_["term"], r_["code"])
        try:
            g = float(r_["gpa"])
        except Exception:
            g = -1.0
        if k not in best or (g, r_["term"]) > (best[k][0], best[k][1]["term"]):
            best[k] = (g, r_)
    eff = [v[1] for v in best.values()]
    return eff, recs


def _tab(url, post=None, timeout=30):
    """取页面并解析所有表格，返回 ([(head, rows)], raw_html)"""
    t = s_post(url, post, timeout) if post is not None else s_get(url, timeout)
    out = []
    for tb in re.findall(r"<table[^>]*>.*?</table>", t, flags=re.S | re.I):
        head, rows = [], []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tb, flags=re.S | re.I):
            cs = [clean_cell(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
            cs = [c for c in cs if c]
            if not cs:
                continue
            if not head:
                head = cs
            else:
                rows.append(cs)
        joined = " ".join(head)
        if "请选择" in joined or "第1周" in joined or len(joined) > 200:
            continue
        if head and rows:
            out.append((head, rows))
    return out, t


def _show(tabs, limit=200, title=""):
    if title:
        print(f"  {title}\n")
    if not tabs:
        print("  无数据")
        return
    for head, rows in tabs:
        print("  " + " | ".join(head))
        print("  " + "-" * 64)
        for r in rows[:limit]:
            print("  " + " | ".join(r))
        if len(rows) > limit:
            print(f"  ... 共 {len(rows)} 行")
        print()


# ---------------- 基础命令 ----------------

def cmd_doctor(s=None):
    import platform
    ok = True
    print("  环境自检")
    print("  " + "-" * 42)
    print(f"  python   {platform.python_version()}  ({platform.system()})")
    print(f"  工作目录 {WD}")
    print(f"  会话文件 {CK}")
    print(f"  可写     {'✅' if os.access(WD, os.W_OK) else '❌ 无写权限'}")

    try:
        import requests as _r
        print(f"  requests {_r.__version__}  ✅")
    except ImportError:
        print("  requests   ❌ 未安装，请执行: pip install requests")
        ok = False

    for host, label in ((BASE, "教务系统"),):
        try:
            r = requests.get(host + "/", timeout=8, allow_redirects=True)
            print(f"  连通性   {label} HTTP {r.status_code}  ✅")
        except Exception as e:
            print(f"  连通性   {label} ❌ {type(e).__name__}")
            ok = False

    here = os.path.dirname(os.path.abspath(__file__))
    need = [os.path.join(here, "jw.py"),
            os.path.join(os.path.dirname(here), "SKILL.md"),
            os.path.join(os.path.dirname(here), "references", "api.md")]
    for p in need:
        print(f"  {'✅' if os.path.exists(p) else '❌'} {os.path.relpath(p, os.path.dirname(here))}")
        if not os.path.exists(p):
            ok = False

    skilldir = os.path.dirname(here)
    base = os.path.basename(os.path.dirname(skilldir))
    if base == "ycust-jwxt" and os.path.basename(skilldir) == "ycust-jwxt":
        print("  ⚠️  检测到目录嵌套：.../ycust-jwxt/ycust-jwxt/SKILL.md")
        ok = False

    print()
    print("  ✅ 一切正常，可以直接使用" if ok else "  ⚠️  存在上述问题，请先修复")
    return 0 if ok else 1


_INFO_KEYS = {
    "院系", "专业", "学制", "班级", "学号", "姓名", "性别", "姓名拼音",
    "出生日期", "婚否", "本人电话", "专业方向", "政治面貌", "籍贯",
    "入党团时间", "民族", "学习形式", "学习层次", "外语种类",
    "家庭现住址", "下车火车站", "邮政编码", "家庭电话", "联系人",
    "入学日期", "毕业日期", "入学考号", "身份证编号", "考生号",
}
_INFO_SECTIONS = {"学习及工作简历", "家庭成员情况", "学籍变动情况",
                  "奖励情况", "处分情况", "学籍卡片"}


def cmd_info(s):
    t = dec(s.get(BASE + "/grxx/xsxx", timeout=25))
    tb = None
    for cand in re.findall(r"<table[^>]*>.*?</table>", t, flags=re.S | re.I):
        if "姓名" in cand and ("院系" in cand or "学号" in cand):
            tb = cand
            break
    if not tb:
        print("  学籍卡片解析失败（页面结构可能变了）")
        return

    info = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tb, flags=re.S | re.I):
        cells = [clean_cell(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
        if cells and re.sub(r"\s+", "", cells[0]) in _INFO_SECTIONS:
            break
        for c in cells:
            for m in re.finditer(r"([\u4e00-\u9fa5]{2,8})\s*[：:]\s*([^：:]*)", c):
                k, v = m.group(1), m.group(2).strip()
                if k in _INFO_KEYS and v:
                    info[k] = v
        i = 0
        while i < len(cells):
            key = re.sub(r"\s+", "", cells[i])
            if key in _INFO_KEYS and i + 1 < len(cells):
                val = cells[i + 1].strip()
                if val and re.sub(r"\s+", "", val) not in _INFO_KEYS and key not in info:
                    info[key] = val
                i += 2
            else:
                i += 1

    if not info:
        print("  未解析到字段")
        return

    order = ["院系", "专业", "学制", "班级", "学号", "姓名", "性别", "姓名拼音",
             "出生日期", "民族", "政治面貌", "籍贯", "婚否", "入学日期", "毕业日期",
             "学习层次", "学习形式", "外语种类", "入党团时间", "专业方向",
             "本人电话", "家庭电话", "联系人", "家庭现住址", "下车火车站",
             "邮政编码", "入学考号", "身份证编号"]
    SENSITIVE = {"身份证编号", "入学考号", "本人电话", "家庭电话", "邮政编码", "家庭现住址"}

    def mask(k, v):
        if RAW or k not in SENSITIVE:
            return v
        if k in ("身份证编号", "本人电话", "家庭电话") and len(v) > 8:
            return v[:4] + "*" * (len(v) - 8) + v[-4:]
        return v

    for k in order:
        if k in info:
            print(f"  {k:<8}{mask(k, info[k])}")
    for k, v in info.items():
        if k not in order:
            print(f"  {k:<8}{mask(k, v)}")


def cmd_grades(s, gpa=False, term=None, show_all=False, as_json=False):
    eff, recs = fetch_grades(s, term=term, dedup="none" if show_all else "cross_term")

    if as_json:
        print(json.dumps({"total": len(eff), "raw_total": len(recs), "grades": eff},
                         ensure_ascii=False, indent=2))
        return

    if not gpa:
        print(f"{'学期':<12}{'课程':<26}{'成绩':>6}{'学分':>6}{'绩点':>6}")
        for r_ in sorted(eff, key=lambda x: (x["term"], x["name"])):
            print(f"{r_['term']:<12}{r_['name'][:24]:<26}{r_['score']:>6}{r_['credit']:>6}{r_['gpa']:>6}")
        if show_all:
            print(f"\n共 {len(eff)} 条原始记录（含重修/重复）")
        else:
            print(f"\n共 {len(eff)} 门（原始 {len(recs)} 条，去重 {len(recs)-len(eff)} 条重复/重修）")
        return

    def num(x):
        try:
            return float(x)
        except Exception:
            return 0.0

    terms = sorted({x["term"] for x in eff})
    tc = tg = 0.0
    print(f"{'学期':<14}{'门数':>6}{'学分':>8}{'加权绩点':>10}")
    for tm in terms:
        rs = [x for x in eff if x["term"] == tm]
        c = sum(num(x["credit"]) for x in rs)
        cg = sum(num(x["credit"]) * num(x["gpa"]) for x in rs)
        tc += c
        tg += cg
        print(f"{tm:<14}{len(rs):>6}{c:>8.1f}{(cg/c if c else 0):>10.3f}")
    print(f"{'合计':<14}{len(eff):>6}{tc:>8.1f}{(tg/tc if tc else 0):>10.3f}")


def cmd_watch_grades(s, term=None, as_json=False):
    """对比本地快照，检测期末新出分或成绩变动"""
    eff, _ = fetch_grades(s, term=term, dedup="cross_term")
    cur = {f"{r['term']}|{r['code']}": r for r in eff}

    old = {}
    is_init = not os.path.exists(SNAP_FILE)
    if not is_init:
        try:
            old = json.load(open(SNAP_FILE, encoding="utf-8"))
        except Exception:
            is_init = True

    added = [cur[k] for k in cur if k not in old]
    changed = [cur[k] for k in cur if k in old and (
        old[k].get("score") != cur[k].get("score") or old[k].get("gpa") != cur[k].get("gpa")
    )]

    # 更新快照（仅在查全量或显式有数据时覆盖对应键）
    merged = dict(old)
    merged.update(cur)
    with open(SNAP_FILE, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)

    if as_json:
        print(json.dumps({
            "initialized": is_init,
            "term_filter": term or "all",
            "total": len(cur),
            "added": added,
            "changed": changed,
        }, ensure_ascii=False, indent=2))
        return

    if is_init:
        print(f"  ✅ 已初始化成绩快照（共 {len(cur)} 门 → {SNAP_FILE}）")
        print("  下次运行 watch-grades 将自动对比并播报新出分课程。")
        return

    if not added and not changed:
        print(f"  暂无新出分（当前共 {len(cur)} 门，筛选: {term or '全部学期'}）")
        return

    if added:
        print(f"  🎉 发现 {len(added)} 门新出分课程：")
        for r_ in sorted(added, key=lambda x: (x["term"], x["name"])):
            print(f"    + [{r_['term']}] {r_['name']}  成绩: {r_['score']}  学分: {r_['credit']}  绩点: {r_['gpa']}")
    if changed:
        print(f"  🔄 发现 {len(changed)} 门成绩变动：")
        for r_ in sorted(changed, key=lambda x: (x["term"], x["name"])):
            prev = old[f"{r_['term']}|{r_['code']}"]
            print(f"    ~ [{r_['term']}] {r_['name']}  {prev.get('score')} → {r_['score']} (绩点 {prev.get('gpa')} → {r_['gpa']})")


# ---------------- 课表解析 + .ics 导出 ----------------

def _parse_timetable_grid(s, term=None):
    """解析个人课表，同时提取 kbcontent1 与隐藏的 kbcontent（含任课教师）"""
    real_term = term or detect_current_term(s)
    url = BASE + "/xskb/xskb_list.do" + (f"?xnxq01id={real_term}" if real_term else "")
    t = dec(s.get(url, timeout=25))

    tb = re.search(r'<table[^>]*id="kbtable"[^>]*>(.*?)</table>', t, re.S | re.I)
    if not tb:
        return real_term, [], [], t
    html_tb = tb.group(1)

    head = re.search(r"<tr[^>]*>(.*?)</tr>", html_tb, re.S | re.I)
    days = [re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", x))
            for x in re.findall(r"<th[^>]*>(.*?)</th>", head.group(1), re.S | re.I)]
    days = [d for d in days if d and d != "&nbsp;"]
    if not days:
        days = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html_tb, re.S | re.I)[1:]
    grid = []  # [(period_label, period_code, {day_idx: [course_dict, ...]})]

    for row_idx, tr in enumerate(rows):
        ths = re.findall(r"<th[^>]*>(.*?)</th>", tr, re.S | re.I)
        period = re.sub(r"\s+|&nbsp;", "", re.sub(r"<[^>]+>", "", ths[0])) if ths else ""
        # 跳过表尾备注行
        if "备注" in period:
            continue
        pcode = PERIOD_INDEX_MAP.get(str(row_idx + 1), "")
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)
        cell_map = {}

        for di, td in enumerate(tds):
            # 优先读完整版 class="kbcontent"（含老师、班级、周次、教室）
            divs = re.findall(r'<div[^>]*class="kbcontent"[^>]*>(.*?)</div>', td, re.S | re.I)
            is_detail = True
            if not divs or all(not clean_cell(d) for d in divs):
                divs = re.findall(r'<div[^>]*class="kbcontent1"[^>]*>(.*?)</div>', td, re.S | re.I)
                is_detail = False

            items = []
            for b in divs:
                if not clean_cell(b):
                    continue
                # 按 ----- 拆分同一格多门课
                chunks = re.split(r"-{5,}", b)
                for ch in chunks:
                    if not clean_cell(ch):
                        continue
                    teacher = ""
                    room = ""
                    weeks = ""
                    m_t = re.search(r"<font[^>]*title=['\"]老师['\"][^>]*>(.*?)</font>", ch, re.S | re.I)
                    if m_t:
                        teacher = clean_cell(m_t.group(1))
                    m_r = re.search(r"<font[^>]*title=['\"](?:上课地点|教室)['\"][^>]*>(.*?)</font>", ch, re.S | re.I)
                    if m_r:
                        room = clean_cell(m_r.group(1))
                    # 提取周次：支持 kbcontent 的 1,4-5,7-16(全部)[01-02节] 与 kbcontent1 的 <font title='周次(节次)'>
                    m_w = re.search(r"(\d[\d,\-]*(?:\((?:全部|单周|双周|单|双)\)))\s*(?:\[[\d\-]+节\])?", clean_cell(ch))
                    m_wf = re.search(r"<font[^>]*title=['\"]周次[^'\"]*['\"][^>]*>(.*?)</font>", ch, re.S | re.I)
                    if m_wf:
                        wf_txt = clean_cell(m_wf.group(1))
                        mw2 = re.search(r"(\d[\d,\-]*(?:\([^)]+\))?)", wf_txt)
                        weeks = mw2.group(1) if mw2 else wf_txt
                    elif m_w:
                        weeks = m_w.group(1)

                    # 课程名：第一个 <br> 之前
                    first_line = re.split(r"<br\s*/?>", ch, maxsplit=1, flags=re.I)[0]
                    name = clean_cell(first_line)
                    # 去掉尾部的 [48][限选] 保留为 meta
                    meta = ""
                    m_meta = re.search(r"(\[\d+\](?:\[[^\]]+\])?)$", name)
                    if m_meta:
                        meta = m_meta.group(1)
                        name = name[:m_meta.start()].strip()
                    if not name:
                        continue
                    items.append({
                        "name": name, "meta": meta, "teacher": teacher,
                        "room": room, "weeks": weeks, "detail": is_detail,
                    })
            if items:
                cell_map[di] = items
        if cell_map or period:
            grid.append((period, pcode, cell_map))

    return real_term, days, grid, t


def cmd_timetable(s, term=None):
    real_term, days, grid, raw = _parse_timetable_grid(s, term)
    if not grid:
        if "未查询到数据" in raw:
            print("  没有课表数据（可能该学期无课，或学期参数不对）")
        else:
            print("  课表解析失败，请确认学期格式如 2026-2027-1")
        return

    total = sum(len(v) for _, _, cm in grid for v in cm.values())
    print(f"  {real_term} · 共 {total} 个课程时段\n")

    for di, day in enumerate(days):
        slots = []
        for period, _, cm in grid:
            if di in cm:
                for item in cm[di]:
                    slots.append((period, item))
        if not slots:
            continue
        print(f"  【{day}】")
        for period, item in slots:
            title = item["name"] + (f" {item['meta']}" if item["meta"] else "")
            print(f"    {period:<10}{title}")
            parts = []
            if item["teacher"]:
                parts.append(f"师:{item['teacher']}")
            if item["weeks"]:
                parts.append(f"周:{item['weeks']}")
            if item["room"]:
                parts.append(f"室:{item['room']}")
            if parts:
                print(f"    {'':<10}{'  '.join(parts)}")
        print()


def _parse_week_list(week_str):
    """把 '1,4-5,7-16(全部)' / '1-15(单)' 解析成整数周次列表"""
    if not week_str:
        return []
    parity = None
    if "单" in week_str:
        parity = 1
    elif "双" in week_str:
        parity = 0
    core = re.sub(r"\([^)]*\)", "", week_str)
    weeks = set()
    for part in core.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            if a.isdigit() and b.isdigit():
                for w in range(int(a), int(b) + 1):
                    if parity is None or w % 2 == parity:
                        weeks.add(w)
        elif part.isdigit():
            w = int(part)
            if parity is None or w % 2 == parity:
                weeks.add(w)
    return sorted(weeks)


def _get_week1_monday(s, term=None):
    """从教学周历 /jxzl/jxzl_query 精确推算第 1 周周一的 date"""
    real_term = term or detect_current_term(s)
    t = dec(s.post(BASE + "/jxzl/jxzl_query", data={"xnxq01id": real_term}, timeout=20))
    if "星期一" not in t:
        t = dec(s.get(BASE + "/jxzl/jxzl_query", timeout=20))

    # 解析学年：2026-2027-1 -> 秋季起于 2026 年；2026-2027-2 -> 春季起于 2027 年
    m_yr = re.match(r"(\d{4})-(\d{4})-(\d)", real_term or "")
    start_year = int(m_yr.group(1)) if (m_yr and m_yr.group(3) == "1") else (int(m_yr.group(2)) if m_yr else date.today().year)

    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
        cs = [clean_cell(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
        cs = [c for c in cs if c]
        if cs and cs[0] == "1" and len(cs) >= 7:
            # 找任意带「MM月DD日」的列（通常是周六 index=6 或周日 index=7）
            for idx in range(1, min(8, len(cs))):
                m = re.search(r"(\d{1,2})月(\d{1,2})日", cs[idx])
                if m:
                    d = date(start_year, int(m.group(1)), int(m.group(2)))
                    return d - timedelta(days=idx - 1)
    return None


def cmd_ics(s, term=None, out_path=None):
    """导出标准 .ics 日历文件（可直接导入 iOS / Android / Google 日历）"""
    real_term, days, grid, _ = _parse_timetable_grid(s, term)
    if not grid:
        print("  课表为空，无法导出 .ics")
        return
    wk1_mon = _get_week1_monday(s, real_term)
    if not wk1_mon:
        print("  未能从教学周历解析第 1 周开学日期，无法生成精确日历")
        return

    out = out_path or os.path.join(WD, f"timetable_{real_term}.ics")
    now_utc = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ycust-jwxt//Schedule Export//ZH",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:银川科技学院课表 {real_term}",
        "X-WR-TIMEZONE:Asia/Shanghai",
    ]
    cnt = 0
    for period, pcode, cm in grid:
        for di, items in cm.items():
            for item in items:
                st_hm, en_hm = get_period_time(pcode, item.get("room", ""))
                sh, sm = map(int, st_hm.split(":"))
                eh, em = map(int, en_hm.split(":"))
                weeks = _parse_week_list(item["weeks"])
                for w in weeks:
                    cls_date = wk1_mon + timedelta(days=(w - 1) * 7 + di)
                    dt_s = datetime(cls_date.year, cls_date.month, cls_date.day, sh, sm)
                    dt_e = datetime(cls_date.year, cls_date.month, cls_date.day, eh, em)
                    uid = f"{real_term}-w{w}-d{di}-{pcode}-{cnt}@ycust-jwxt"
                    desc_parts = [f"第{w}周 {period}"]
                    if item["teacher"]:
                        desc_parts.append(f"教师: {item['teacher']}")
                    if item["meta"]:
                        desc_parts.append(item["meta"])
                    lines += [
                        "BEGIN:VEVENT",
                        f"UID:{uid}",
                        f"DTSTAMP:{now_utc}",
                        f"DTSTART;TZID=Asia/Shanghai:{dt_s:%Y%m%dT%H%M%S}",
                        f"DTEND;TZID=Asia/Shanghai:{dt_e:%Y%m%dT%H%M%S}",
                        f"SUMMARY:{item['name']}",
                        f"LOCATION:{item['room']}",
                        f"DESCRIPTION:{' | '.join(desc_parts)}",
                        "END:VEVENT",
                    ]
                    cnt += 1
    lines.append("END:VCALENDAR")
    with open(out, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\r\n".join(lines) + "\r\n")
    print(f"  ✅ 已导出 {cnt} 条日程（第 1 周周一: {wk1_mon}）→ {out}")


# ---------------- 空教室 / 教师课表 / 班级课表 ----------------

def cmd_rooms(s, term=None, week=None, day=None, period=None, building=None):
    """查空教室 —— 基于 /kbcx/kbxx_classroom_ifr 全校教室课表矩阵"""
    real_term = term or detect_current_term(s)
    if not week:
        wk1_mon = _get_week1_monday(s, real_term)
        if wk1_mon:
            diff = (date.today() - wk1_mon).days
            week = str(max(1, min(20, diff // 7 + 1)))
        else:
            week = "1"
    day_idx = int(day) if day else (date.today().weekday() + 1)  # 1..7
    if not 1 <= day_idx <= 7:
        print("  --day 须为 1~7（周一到周日）")
        return

    p_code = PERIOD_INDEX_MAP.get(str(period or "").strip(), "") if period else ""
    periods = ["0102", "0304", "0506", "0708", "0910"]
    target_ps = [p_code] if p_code else periods

    r = s.post(BASE + "/kbcx/kbxx_classroom_ifr",
               data={"xnxqh": real_term, "skyx": "", "xqid": "", "jzwid": "",
                     "zc1": str(week), "zc2": str(week), "jc1": "", "jc2": ""},
               timeout=35)
    t = dec(r)
    day_names = ["", "周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    free_by_p = {p: [] for p in target_ps}
    total_rooms = 0

    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
        tds = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)
        if len(tds) < 36:
            continue
        room = clean_cell(tds[0])
        if not room or "教室" in room:
            continue
        if building and building.upper() not in room.upper():
            continue
        total_rooms += 1
        base_col = 1 + (day_idx - 1) * 5
        for p in target_ps:
            pi = periods.index(p)
            cell = clean_cell(tds[base_col + pi])
            if not cell:
                free_by_p[p].append(room)

    print(f"  空教室查询 · {real_term} 第 {week} 周 {day_names[day_idx]}"
          + (f" · 教学楼过滤: {building}" if building else "")
          + f"（扫描 {total_rooms} 间教室）\n")
    if total_rooms == 0:
        print("  未匹配到教室（检查学期或 --building 关键字，如 A2 / A6 / A8）")
        return
    for p in target_ps:
        rms = free_by_p[p]
        tm_rng = "-".join(PERIOD_TIMES[p])
        print(f"  【{p}节 ({tm_rng})】空闲 {len(rms)} 间")
        if rms:
            # 按行紧凑展示
            for i in range(0, min(len(rms), 60), 6):
                print("    " + "  ".join(f"{x:<12}" for x in rms[i:i+6]))
            if len(rms) > 60:
                print(f"    ... 另有 {len(rms)-60} 间（可用 --building A8 缩小范围）")
        print()


def _query_kbcx_matrix(s, path, keyword, term=None, label=""):
    if not keyword:
        print(f"  请提供{label}关键字")
        return
    real_term = term or detect_current_term(s)
    r = s.post(BASE + path,
               data={"xnxqh": real_term, "skyx": "", "zc1": "", "zc2": "", "jc1": "", "jc2": ""},
               timeout=35)
    t = dec(r)
    day_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    periods = ["0102", "0304", "0506", "0708", "0910"]
    hits = 0
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
        tds = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)
        if len(tds) < 36:
            continue
        title = clean_cell(tds[0])
        if keyword.lower() not in title.lower():
            continue
        hits += 1
        print(f"  【{title}】({real_term})")
        for d in range(7):
            for pi, p in enumerate(periods):
                cell = clean_cell(tds[1 + d * 5 + pi])
                if cell:
                    print(f"    {day_names[d]} {p}节  {cell[:100]}")
        print()
        if hits >= 10:
            print("  （已展示前 10 条匹配，请用更精确关键字缩小范围）")
            break
    if not hits:
        print(f"  未在 {real_term} 中找到包含「{keyword}」的{label}课表")


def cmd_teachertable(s, keyword=None, term=None):
    _query_kbcx_matrix(s, "/kbcx/kbxx_teacher_ifr", keyword, term, label="教师")


def cmd_classtable(s, keyword=None, term=None):
    _query_kbcx_matrix(s, "/kbcx/kbxx_xzb_ifr", keyword, term, label="班级")


# ---------------- 教学评价（完整链路 + 安全预览） ----------------

def _extract_eval_links(html_text, pattern):
    """从 href / onclick 中提取评教跳转 URL"""
    urls = []
    for m in re.finditer(r'(?:href|onclick)\s*=\s*["\']([^"\']*' + pattern + r'[^"\']*)["\']', html_text, re.I):
        raw = html.unescape(m.group(1))
        m_u = re.search(r"(/[^\s'\"()]*?" + pattern + r"[^\s'\"()]*)", raw, re.I)
        if m_u:
            u = m_u.group(1)
        else:
            u = raw
        if u not in urls:
            urls.append(u)
    return urls


def cmd_eval(s):
    """教学评价 —— 查看评价批次与可进入的评教链接"""
    tabs, raw = _tab("/xspj/xspj_find.do")
    _show(tabs, title="教学评价")
    links = _extract_eval_links(raw, r"xspj_list\.do")
    if links:
        print("  检测到开放的评价批次入口：")
        for i, u in enumerate(links, 1):
            print(f"    [{i}] {u}")
        print("\n  运行 `jw.py eval-auto` 可预览待评课程与自动评分方案（默认不提交）。")


def cmd_eval_auto(s, mode="high", comment="", submit=False, save_only=False, dump=False):
    """强智教学评价完整链路：xspj_find -> xspj_list -> xspj_edit -> xspj_save

    默认安全模式（--dry-run）：只解析并预览拟提交分数，不写入服务器。
    传 --save 执行保存（issubmit=0），传 --submit 执行正式提交（issubmit=1）。
    mode='high'（默认）：除最后一项选次高分外其余选最高分，规避强智防全满分校验。
    """
    dump_dir = os.path.join(WD, "eval_dump") if dump else None
    if dump_dir:
        os.makedirs(dump_dir, exist_ok=True)

    find_html = dec(s.get(BASE + "/xspj/xspj_find.do", timeout=25))
    if dump_dir:
        open(os.path.join(dump_dir, "01_xspj_find.html"), "w", encoding="utf-8").write(find_html)

    batch_urls = _extract_eval_links(find_html, r"xspj_list\.do")
    if not batch_urls:
        print("  当前没有开放的教学评价批次（/xspj/xspj_find.do 未返回进入评价入口）。")
        if dump_dir:
            print(f"  已保存原始页面至 {dump_dir}/01_xspj_find.html")
        return

    action_label = "正式提交 (issubmit=1)" if submit else ("保存草稿 (issubmit=0)" if save_only else "DRY-RUN 预览（不提交）")
    print(f"  教学评价自动处理 · 模式={mode} · 动作={action_label}\n")

    total_todo = 0
    total_done = 0

    for bi, bu in enumerate(batch_urls, 1):
        full_bu = urljoin(BASE + "/", bu)
        list_html = dec(s.get(full_bu, timeout=25))
        if dump_dir:
            open(os.path.join(dump_dir, f"02_xspj_list_{bi}.html"), "w", encoding="utf-8").write(list_html)

        edit_urls = _extract_eval_links(list_html, r"xspj_edit\.do")
        print(f"  批次 [{bi}] 发现 {len(edit_urls)} 条评价条目")
        if not edit_urls:
            continue

        for ei, eu in enumerate(edit_urls, 1):
            # 判断是否为已评只读（强智通常在 URL 或行内带 type=view 或 已评）
            if "type=view" in eu.lower():
                continue
            full_eu = urljoin(BASE + "/", eu)
            edit_html = dec(s.get(full_eu, timeout=25))
            if dump_dir:
                open(os.path.join(dump_dir, f"03_xspj_edit_{bi}_{ei}.html"), "w", encoding="utf-8").write(edit_html)

            # 提取表单 action 与隐藏字段
            m_act = re.search(r'<form[^>]*action=["\']([^"\']*xspj_save[^"\']*)["\']', edit_html, re.I)
            save_action = urljoin(BASE + "/", html.unescape(m_act.group(1))) if m_act else (BASE + "/xspj/xspj_save.do")

            payload = []
            # 收集 hidden input
            for m in re.finditer(r'<input[^>]*type=["\']hidden["\'][^>]*>', edit_html, re.I):
                tag = m.group(0)
                nm = re.search(r'name=["\']([^"\']+)["\']', tag, re.I)
                vl = re.search(r'value=["\']([^"\']*)["\']', tag, re.I)
                if nm:
                    payload.append((nm.group(1), html.unescape(vl.group(1)) if vl else ""))

            # 收集所有 radio 评分项（按 name 分组保留出现顺序）
            radio_groups = []
            radio_map = {}
            for m in re.finditer(r'<input[^>]*type=["\']radio["\'][^>]*>', edit_html, re.I):
                tag = m.group(0)
                nm = re.search(r'name=["\']([^"\']+)["\']', tag, re.I)
                vl = re.search(r'value=["\']([^"\']*)["\']', tag, re.I)
                if not nm:
                    continue
                k = nm.group(1)
                v = html.unescape(vl.group(1)) if vl else ""
                if k not in radio_map:
                    radio_map[k] = []
                    radio_groups.append(k)
                radio_map[k].append(v)

            if not radio_groups:
                print(f"    [{ei}] 未检测到可填写的单选指标（可能已提交或结构特殊）")
                continue

            total_todo += 1
            chosen = []
            for idx, rk in enumerate(radio_groups):
                opts = radio_map[rk]
                # 默认第 0 项为最高分；mode=='high' 时最后一项选第 1 项（次高分）避开全满分拦截
                pick_idx = 1 if (mode == "high" and idx == len(radio_groups) - 1 and len(opts) > 1) else 0
                payload.append((rk, opts[pick_idx]))
                chosen.append(f"{rk}={opts[pick_idx]}")

            # 主观评语框（常见 name: jynr）
            for m in re.finditer(r'<textarea[^>]*name=["\']([^"\']+)["\']', edit_html, re.I):
                payload.append((m.group(1), comment or "老师教学认真负责，讲解清晰，收获很大。"))

            # 控制保存 vs 正式提交
            issubmit_val = "1" if submit else "0"
            payload = [(k, v) for k, v in payload if k.lower() != "issubmit"]
            payload.append(("issubmit", issubmit_val))

            # 提取课程/教师标题便于展示
            title_m = re.search(r"(?:课程名称|教师)[：:]\s*([^\s<]{2,30})", clean_cell(edit_html))
            label = title_m.group(0) if title_m else f"条目#{ei}"

            if not submit and not save_only:
                print(f"    [预览] {label} | 指标 {len(radio_groups)} 项 | 首尾选项: {chosen[0]} ... {chosen[-1]}")
                continue

            resp = s.post(save_action, data=payload, headers={"Referer": full_eu}, timeout=25)
            rt = dec(resp)
            ok_flag = ("成功" in rt) or (resp.status_code in (200, 302) and "错误" not in rt and "失败" not in rt)
            if ok_flag:
                total_done += 1
            print(f"    [{'✅' if ok_flag else '❌'}] {label} | HTTP {resp.status_code} | 指标 {len(radio_groups)} 项")
            time.sleep(0.5)

    print(f"\n  汇总：待评 {total_todo} 项，已处理 {total_done} 项" + ("（预览模式未写入）" if not (submit or save_only) else ""))


# ---------------- 其他只读与统计命令 ----------------

def cmd_hours(s, term=None):
    eff, _ = fetch_grades(s, term=term, dedup="cross_term")
    if not eff:
        print("  没有成绩记录")
        return

    def num(x):
        try:
            return float(x)
        except Exception:
            return 0.0

    print(f"{'学期':<14}{'课程':<26}{'学分':>6}{'学时':>6}")
    print("-" * 52)
    terms = sorted({x["term"] for x in eff})
    grand = 0.0
    for tm in terms:
        rs = [x for x in eff if x["term"] == tm]
        sub = 0.0
        for x in rs:
            h = num(x["hours"])
            sub += h
            print(f"{x['term']:<14}{x['name'][:24]:<26}{num(x['credit']):>6.1f}{h:>6.0f}")
        print(f"{'':<14}{'小计':<26}{sum(num(x['credit']) for x in rs):>6.1f}{sub:>6.0f}\n")
        grand += sub
    print("-" * 52)
    print(f"{'合计':<14}{len(eff)} 门{'':<19}{sum(num(x['credit']) for x in eff):>6.1f}{grand:>6.0f}")


def cmd_calendar(s, term=None):
    t = dec(s.post(BASE + "/jxzl/jxzl_query", data={"xnxq01id": term}, timeout=25)) if term else dec(s.get(BASE + "/jxzl/jxzl_query", timeout=25))
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
        cs = [clean_cell(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
        cs = [c for c in cs if c]
        if cs and (cs[0].isdigit() or cs[0] == "星期一"):
            rows.append(cs)
    if not rows:
        print("  没有周历数据")
        return
    body = [r for r in rows[1:] if r[0].isdigit()]
    print(f"  教学周历  共 {len(body)} 周\n")
    print(f"  {'周':<4}{'周一':<8}{'周二':<8}{'周三':<8}{'周四':<8}{'周五':<8}{'周六':<12}{'周日':<12}备注")
    for r in body:
        g = lambda i: r[i] if i < len(r) else ""
        print(f"  {g(0):<4}{g(1):<8}{g(2):<8}{g(3):<8}{g(4):<8}{g(5):<8}{g(6):<12}{g(7):<12}{g(8)}")


def cmd_page(s, key=None):
    PAGES = {
        "周历": "/jxzl/jxzl_query",     "桌面": "/jxzl/jxzl_query",
        "学籍": "/xsxj/xjxxgl.do",
        "实践": "/view/syjx/syyy_find.jsp",
        "评价": "/xspj/xspj_find.do",    "评教": "/xspj/xspj_find.do",
        "交流": "/jlsgl/jlxm_find.do",
        "执行计划": "/pyfa/pyfa_query",
        "方案": "/pyfa/topyfamx",
        "公告": "/ggly/ysgg_query",
        "留言": "/ggly/ysly_query",
        "进度": "/xkgl/skjhQuery.do",
        "社会考试": "/xsdjks/xsdjks_list",
        "预选": "/xkgl/xsyxgl",
        "辅修": "/fxgl/fxbmxx_query",
        "教材": "/xsjc/xsjc",
        "实验课表": "/syjx/toXskb.do",
        "班级课表": "/kbcx/kbxx_xzb",
        "教师课表": "/kbcx/kbxx_teacher",
        "教室课表": "/kbcx/kbxx_classroom",
        "个人设置": "/grsz/grsz_xggrxx.do",
    }
    if not key:
        print("  可用页面：")
        for k in PAGES:
            print(f"    {k}")
        return
    hit = next(((k, v) for k, v in PAGES.items() if key in k or k in key), None)
    if not hit:
        print(f"  未找到页面「{key}」，可用：{' '.join(PAGES)}")
        return
    label, path = hit
    tabs, t = _tab(path)
    print(f"  {label}  {path}  ({len(t)} 字节)\n")
    _show(tabs, limit=25)


def cmd_plan(s, term=None):
    tabs, _ = _tab("/pyfa/pyfa_query")
    if term:
        tabs = [(h, [r for r in rows if any(term in c for c in r)]) for h, rows in tabs]
        tabs = [(h, rows) for h, rows in tabs if rows]
    _show(tabs, title="执行计划")


def cmd_teaching(s, term=None):
    real_term = term or detect_current_term(s)
    tabs, _ = _tab("/xkgl/skjhxx", {"xnxqid": real_term})
    _show(tabs, title=f"教学进度 {real_term}")


def cmd_society(s):
    tabs, _ = _tab("/xsdjks/xsdjks_list")
    if not tabs:
        print("  无社会考试信息")
        return
    names = ["可报名的社会考试", "已报名的社会考试"]
    for i, (head, rows) in enumerate(tabs):
        print(f"  【{names[i] if i < len(names) else '表格'+str(i+1)}】")
        print("  " + " | ".join(head))
        for r in rows:
            print("  " + " | ".join(r))
        print()


def cmd_textbook(s, term=None):
    tabs, _ = _tab("/xsjc/xsjc")
    _show(tabs, title="教材账目")


def cmd_exchange(s):
    tabs, _ = _tab("/jlsgl/jlxm_find.do")
    _show(tabs, title="交流申请")


def cmd_notice(s, kind="公告"):
    path = "/ggly/ysgg_query" if "公告" in kind else "/ggly/ysly_query"
    tabs, _ = _tab(path)
    _show(tabs, title=kind)


def cmd_practice(s, term=None):
    """实践环节 —— 调用真实 POST 子接口 /syjx/findSyYyKc.do"""
    tabs, _ = _tab("/syjx/findSyYyKc.do", {})
    if not tabs:
        tabs, _ = _tab("/view/syjx/syyy_find.jsp")
    _show(tabs, title="实践环节")


def cmd_labtable(s, term=None):
    url = "/syjx/toXskb.do" + (f"?xnxq01id={term}" if term else "")
    tabs, _ = _tab(url)
    if not tabs:
        print("  实验课表为空（本学期可能无实验课）")
        return
    _show(tabs, title="实验课表")


def cmd_preselect(s):
    """学生预选管理 —— 调用真实 POST 子接口 /xkgl/xsyxxk"""
    tabs, _ = _tab("/xkgl/xsyxxk", {})
    if not tabs:
        tabs, _ = _tab("/xkgl/xsyxgl")
    _show(tabs, title="预选管理")


def cmd_minor(s, term=None):
    """辅修报名 —— 调用真实 POST 子接口 /fxgl/fxbmxx"""
    tabs, _ = _tab("/fxgl/fxbmxx", {})
    if not tabs:
        tabs, _ = _tab("/fxgl/fxbmxx_query")
    _show(tabs, title="辅修报名")


def cmd_xjxx(s):
    tabs, _ = _tab("/xsxj/xjxxgl.do")
    _show(tabs, title="学籍信息修改记录")


def cmd_missing(s):
    r = s.post(BASE + "/kscj/whdxfcx_list",
               data={"kksj": "", "kcxz": "", "kcmc": ""}, timeout=30)
    t = dec(r)
    recs = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
        cs = [clean_cell(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
        cs = [c for c in cs if c]
        if len(cs) >= 9 and cs[0].isdigit():
            recs.append({"term": cs[1], "name": cs[2], "code": cs[3],
                         "type": cs[4], "attr": cs[5], "credit": cs[6],
                         "dept": cs[7], "status": cs[8]})
    if not recs:
        print("  全部已修完")
        return

    def num(x):
        try:
            return float(x)
        except Exception:
            return 0.0

    uniq = {}
    for r_ in recs:
        if r_["name"] not in uniq:
            uniq[r_["name"]] = r_
    print(f"  官方未获得学分记录 {len(recs)} 条，去重后 {len(uniq)} 门\n")
    by = defaultdict(list)
    for r_ in uniq.values():
        by[r_["attr"]].append(r_)
    for attr in ("必修", "限选", "选修"):
        if attr not in by:
            continue
        tot = sum(num(x["credit"]) for x in by[attr])
        print(f"  【{attr}】{len(by[attr])} 门 / {tot:.1f} 学分")
        for x in sorted(by[attr], key=lambda z: (z["term"], z["name"])):
            print(f"     {x['term']:<13}{x['name'][:26]:<28}{x['credit']:>4} 学分  {x['status']}")
        print()


def cmd_exams(s, term=None):
    """考试安排 —— 默认查当前学期，传 all 查全部学期"""
    q_term = "" if (term and term.lower() == "all") else (term or detect_current_term(s))
    data = {"xnxq01id": q_term, "xqlb": ""}
    r = s.post(BASE + "/xsks/xsksap_list", data=data, timeout=25)
    t = dec(r)
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
        cs = [clean_cell(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
        cs = [c for c in cs if c]
        if len(cs) >= 5 and cs[0].isdigit():
            rows.append(cs)
    if not rows:
        print(f"  暂无考试安排（学期: {q_term or '全部'}）")
        return
    print(f"  考试安排（学期: {q_term or '全部'}）\n")
    print(f"  {'场次':<8}{'课程':<24}{'考试时间':<20}{'考场':<10}{'座位'}")
    for r_ in rows:
        get = lambda i: r_[i] if i < len(r_) else ""
        print(f"  {get(1):<8}{get(3)[:22]:<24}{get(4):<20}{get(5):<10}{get(6)}")


def cmd_progress(s):
    py = dec(s.get(BASE + "/pyfa/topyfamx", timeout=30))
    cell = [c.strip() for c in strip(py).split("\x01") if c.strip()]
    plan, i = [], 0
    while i < len(cell):
        if re.fullmatch(r"\d{9}", cell[i]):
            plan.append({
                "code": cell[i],
                "name": cell[i+1] if i+1 < len(cell) else "",
                "type": cell[i+2] if i+2 < len(cell) else "",
                "credit": cell[i+3] if i+3 < len(cell) else "",
            })
            i += 4
        else:
            i += 1

    eff, _ = fetch_grades(s, dedup="cross_term")
    passed = set()
    for r_ in eff:
        try:
            if float(r_["gpa"]) > 0:
                passed.add(r_["name"])
        except Exception:
            pass

    def num(x):
        try:
            return float(x)
        except Exception:
            return 0.0

    tot = defaultdict(lambda: [0, 0.0])
    miss = defaultdict(list)
    for p in plan:
        tot[p["type"]][0] += 1
        tot[p["type"]][1] += num(p["credit"])
        if p["name"] not in passed:
            miss[p["type"]].append(p)
    print(f"培养方案 {len(plan)} 门 | 已通过 {len(passed)} 门\n")
    for tp in ("必修", "限选", "选修"):
        if tp not in tot:
            continue
        n, c = tot[tp]
        got = sum(num(x["credit"]) for x in plan if x["type"] == tp and x["name"] in passed)
        print(f"【{tp}】{n} 门 / {c:.1f} 学分 → 已得 {got:.1f}，缺 {c-got:.1f}")
        for m in miss[tp]:
            print(f"    未通过: {m['name'][:30]:<32}{m['credit']:>5} 学分")
        print()


# ==================== 选课（支持多类型选课入口） ====================

XK_RID_HINT = "轮次ID从 /xsxk/xklc_list 或浏览器地址栏 jx0502zbid= 取"


def _xk_get(s, path, tries=6, need=8000):
    last = ""
    for _ in range(tries):
        try:
            t = dec(s.get(BASE + path, timeout=18, headers={"Referer": BASE + "/xsxk/xklc_list"}))
        except Exception:
            t = ""
        if len(t) > need and "用户登录" not in t:
            return t, True
        if t:
            last = f"{len(t)}B"
        time.sleep(1)
    return last, False


def _xk_post(s, path, data, referer="/xsxkkc/comeInGgxxkxk", tries=8):
    for _ in range(tries):
        try:
            r = s.post(BASE + path, data=data, timeout=30,
                       headers={"Referer": BASE + referer})
            t = dec(r).strip()
            if t.startswith("{") or t.startswith("["):
                try:
                    obj = json.loads(t)
                    if isinstance(obj, dict):
                        return obj, True
                except Exception:
                    pass
            if "选课成功" in t:
                return {"success": True, "message": "选课成功"}, True
        except Exception:
            pass
        time.sleep(1)
    return {}, False


def cmd_rounds(s):
    t = dec(s.get(BASE + "/xsxk/xklc_list", timeout=20))
    if "未查询到数据" in t:
        print("  xklc_list 无数据（可能未开放，或轮次入口不在这个页面）")
        print(f"  提示: {XK_RID_HINT}")
        return []
    rs = list(dict.fromkeys(
        re.findall(r"jx0502zbid=([A-Z0-9]{20,})", t) +
        re.findall(r"comeInXkIndx\('([^']+)'\)", t)
    ))
    if not rs:
        print("  未找到轮次ID")
        print(f"  提示: {XK_RID_HINT}")
    for r in rs:
        print(f"  轮次 id = {r}")
    return rs


def cmd_xklist(s, rid=None):
    here = os.path.dirname(os.path.abspath(__file__))
    files = sorted(glob.glob(os.path.join(os.path.dirname(here), "data", "courses_*.json")))
    files += sorted(glob.glob(os.path.join(WD, "..", "xk", "data", "courses_*.json")))
    files += sorted(glob.glob("/workspace/xk/data/courses_*.json"))
    if files:
        f = files[-1]
        try:
            d = json.load(open(f, encoding="utf-8"))
            rows = d.get("aaData") or []
            print(f"  从存档读取: {f}（{len(rows)} 门）\n")
            print(f"  {'课程号':<12}{'课程名':<26}{'学分':>4}{'剩余':>6}")
            print("  " + "-" * 52)
            for r in rows:
                print(f"  {str(r.get('kch',''))[:11]:<12}{str(r.get('kcmc',''))[:24]:<26}"
                      f"{str(r.get('xf','')):>4}{str(r.get('syrs','')):>6}")
            print("\n  提交参数：")
            for r in rows:
                if str(r.get("xf")) in ("2", "1.5"):
                    print(f"    {str(r.get('kcmc',''))[:22]:<24} "
                          f"--kcid {r.get('jx02id')} --jid {r.get('jx0404id')}")
            return
        except Exception as e:
            print("  存档读取失败:", e)
    print("  无课程列表存档。选课开放时请运行：jw.py xkfetch <轮次ID>")


def cmd_xkfetch(s, rid=None, xk_type="ggxxk"):
    if not rid:
        print("  用法: jw.py xkfetch <轮次ID> [--xk-type ggxxk|bxxk|xxxk|bxqjhxk|knjxk|cxxk]")
        return
    enter_url, list_url, _ = XK_TYPES.get(xk_type, XK_TYPES["ggxxk"])
    print("  1/3 轮次页...", flush=True)
    _, ok = _xk_get(s, f"/xsxk/xklc_view?jx0502zbid={rid}", need=8000, tries=10)
    print(f"      {'OK' if ok else '失败'}", flush=True)
    if not ok:
        return
    print("  2/3 选课上下文...", flush=True)
    _, ok2 = _xk_get(s, f"/xsxk/xsxk_index?jx0502zbid={rid}", need=2500, tries=10)
    print(f"      {'OK' if ok2 else '失败'}", flush=True)
    if not ok2:
        return
    print(f"  3/3 选课页 ({xk_type})...", flush=True)
    _, ok3 = _xk_get(s, enter_url, need=4000, tries=10)
    print(f"      {'OK' if ok3 else '失败'}", flush=True)
    if not ok3:
        return

    body = ("sEcho=1&iColumns=9&sColumns=&iDisplayStart=0&iDisplayLength=500"
            "&sSearch=&bRegex=false&iSortCol_0=0&sSortDir_0=asc&iSortingCols=1")
    url = list_url + "?kcxx=&skls=&skxq=&skjc=&sfym=false&sfct=false&szjylb=&sfxx=false"
    print("  拉取列表...", flush=True)
    for _ in range(12):
        try:
            r = s.post(BASE + url, data=body, timeout=30,
                       headers={"Referer": BASE + enter_url, "X-Requested-With": "XMLHttpRequest"})
            t = r.text.strip()
            if t.startswith("{"):
                d = json.loads(t)
                rows = d.get("aaData") or []
                if rows:
                    dd = os.path.join(WD, "xk_data")
                    os.makedirs(dd, exist_ok=True)
                    fn = os.path.join(dd, f"courses_{xk_type}_{rid[:8]}.json")
                    json.dump(d, open(fn, "w", encoding="utf-8"), ensure_ascii=False)
                    print(f"      ★ 成功 {len(rows)} 门 → {fn}", flush=True)
                    return
            time.sleep(1)
        except Exception:
            time.sleep(1)
    print("      列表接口不可用（仅选课开放期间可用）", flush=True)


def cmd_xkresult(s, rid=None):
    if not rid:
        print("  用法: jw.py xkresult <轮次ID>")
        return
    for step, path, need in (
        ("1/3 轮次页", f"/xsxk/xklc_view?jx0502zbid={rid}", 8000),
        ("2/3 选课上下文", f"/xsxk/xsxk_index?jx0502zbid={rid}", 2500),
    ):
        print(f"  {step}...", flush=True)
        _, ok = _xk_get(s, path, need=need)
        print(f"      {'OK' if ok else '失败'}", flush=True)
        if not ok:
            return
    print("  3/3 选课结果...", flush=True)
    t = ""
    for _ in range(6):
        try:
            t = dec(s.get(BASE + "/xsxkjg/comeXkjglb", timeout=20))
        except Exception:
            t = ""
        if len(t) > 5000:
            break
        time.sleep(1)
    if len(t) <= 5000:
        print("      查询失败（服务器繁忙）")
        return
    print()
    cnt = 0
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
        cs = [clean_cell(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
        cs = [c for c in cs if c]
        if len(cs) >= 6 and ("选中" in cs or "退选" in cs):
            cnt += 1
            print("  " + " | ".join(cs[:8]))
    print(f"\n  共 {cnt} 门已选")


def _wait_until(at):
    if not at:
        return
    p = (at.split(":") + ["0", "0"])[:3]
    tgt = datetime.now().replace(hour=int(p[0]), minute=int(p[1]),
                                 second=int(float(p[2])), microsecond=0)
    print(f"  卡点 {tgt:%H:%M:%S}", flush=True)
    while datetime.now() < tgt:
        time.sleep(0.2)


def cmd_xkgrab(s, rid=None, want=None, at=None, kcid=None, jid=None, xk_type="ggxxk"):
    if not rid:
        print("  用法: jw.py xkgrab <轮次ID> --kcid <kcid> --jid <jx0404id>")
        return False

    enter_url, list_url, oper_url = XK_TYPES.get(xk_type, XK_TYPES["ggxxk"])
    _wait_until(at)

    for step, path, need in (
        ("[1] 轮次页", f"/xsxk/xklc_view?jx0502zbid={rid}", 8000),
        ("[2] 选课上下文", f"/xsxk/xsxk_index?jx0502zbid={rid}", 2500),
        (f"[3] 选课页({xk_type})", enter_url, 4000),
    ):
        print(f"  {step}...", flush=True)
        _, ok = _xk_get(s, path, need=need)
        print(f"      {'OK' if ok else '失败'}", flush=True)
        if not ok:
            return False

    if kcid and jid:
        print(f"  [4] 直接提交 kcid={kcid} jid={jid}...", flush=True)
        for n in range(12):
            try:
                r = s.post(BASE + f"{oper_url}?kcid={kcid}&cfbs=",
                           data=f"jx0404id={jid}&xkzy=&trjf=", timeout=25,
                           headers={"Referer": BASE + enter_url})
                txt = r.text.strip()
                print(f"      [{n}] {r.status_code} {txt[:100]}", flush=True)
                if txt.startswith("{"):
                    res = json.loads(txt)
                    if res.get("success"):
                        print("      ★★★ 选课成功", flush=True)
                        return True
                    msg = str(res.get("message") or res.get("msgContent") or "")
                    if msg and msg != "None":
                        if any(k in msg for k in ("已选", "重复", "已经")):
                            print("      （已选过，算成功）", flush=True)
                            return True
                        if "别处登录" in msg:
                            print("      → 会话被挤，需重登", flush=True)
                            return False
            except Exception as e:
                print(f"      [{n}] {type(e).__name__}", flush=True)
            time.sleep(1)
        return False

    names = [x.strip() for x in (want or "").split(",") if x.strip()]
    if not names:
        print("  请用 --want 指定课程名，或用 --kcid/--jid 直接提交")
        return False

    print(f"  [4] 拉课程列表，目标: {','.join(names)}", flush=True)
    body = ("sEcho=1&iColumns=9&sColumns=&iDisplayStart=0&iDisplayLength=300"
            "&sSearch=&bRegex=false&iSortCol_0=0&sSortDir_0=asc&iSortingCols=1")
    url = list_url + "?kcxx=&skls=&skxq=&skjc=&sfym=false&sfct=false&szjylb=&sfxx=false"
    data, ok4 = _xk_post(s, url, body, referer=enter_url)
    rows = data.get("aaData") or [] if ok4 else []
    if not rows:
        print("      列表拉取失败")
        return False

    targets = [r for r in rows if any(n in str(r.get("kcmc", "")) for n in names)]
    if not targets:
        print(f"      未找到目标课程，可选共 {len(rows)} 门")
        return False

    for r in targets:
        tk, tj = r.get("jx02id"), r.get("jx0404id")
        print(f"  [5] 提交 {r.get('kcmc')} (剩余={r.get('syrs')})...", flush=True)
        res, _ = _xk_post(s, f"{oper_url}?kcid={tk}&cfbs=",
                          f"jx0404id={tj}&xkzy=&trjf=", referer=enter_url)
        msg = res.get("message") or res.get("msg") or str(res)
        if res.get("success") or any(k in str(msg) for k in ("已选", "重复")):
            print(f"      ★★★ 选课成功: {r.get('kcmc')}", flush=True)
            return True
        print(f"      {msg}", flush=True)
    print("  全部失败")
    return False


def cmd_grab(s, at=None, want=None, credit=None, rid=None, kcid=None, jid=None, xk_type="ggxxk"):
    if not rid:
        print("  grab 需要轮次ID。请用: jw.py xkgrab <轮次ID> --want 课程名")
        print(f"  {XK_RID_HINT}")
        return False
    return cmd_xkgrab(s, rid, want, at, kcid, jid, xk_type=xk_type)


# ---------------- 入口 ----------------

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=[
        "login", "alive", "keepalive", "info", "grades", "watch-grades",
        "timetable", "ics", "rooms", "teachertable", "classtable",
        "exams", "progress", "missing", "hours", "calendar", "page",
        "plan", "teaching", "society", "textbook", "eval", "eval-auto",
        "exchange", "notice", "practice", "labtable", "preselect", "minor",
        "xjxx", "rounds", "grab", "doctor", "xklist", "xkfetch", "xkresult", "xkgrab"
    ])
    ap.add_argument("arg", nargs="?", default=None, help="位置参数（学期 / 轮次ID / 关键字）")
    ap.add_argument("-u", "--user")
    ap.add_argument("-p", "--pwd")
    ap.add_argument("--gpa", action="store_true")
    ap.add_argument("--all", dest="show_all", action="store_true", help="成绩不去重，显示全部原始记录")
    ap.add_argument("--json", dest="as_json", action="store_true", help="JSON 格式输出")
    ap.add_argument("--term")
    ap.add_argument("--out", help="输出文件路径（用于 ics）")
    ap.add_argument("--week", help="周次（用于 rooms）")
    ap.add_argument("--day", type=int, help="星期 1~7（用于 rooms）")
    ap.add_argument("--period", help="节次 1~5 或 0102/0304/0506/0708/0910（用于 rooms）")
    ap.add_argument("--building", help="教学楼前缀过滤如 A2 / A8（用于 rooms）")
    ap.add_argument("--mode", choices=["high", "perfect"], default="high", help="评教打分策略")
    ap.add_argument("--comment", default="", help="评教主观评语")
    ap.add_argument("--save", action="store_true", help="评教仅保存草稿 (issubmit=0)")
    ap.add_argument("--submit", action="store_true", help="评教正式提交 (issubmit=1)")
    ap.add_argument("--dump", action="store_true", help="评教过程保存原始 HTML 以便调试")
    ap.add_argument("--at")
    ap.add_argument("--want")
    ap.add_argument("--credit", type=float)
    ap.add_argument("--raw", action="store_true", help="显示身份证等敏感字段的完整值")
    ap.add_argument("--kcid", default=None, help="课程 kcid（=jx02id），直接提交用")
    ap.add_argument("--jid", default=None, help="jx0404id，直接提交用")
    ap.add_argument("--xk-type", choices=list(XK_TYPES.keys()), default="ggxxk", help="选课类型入口")
    a = ap.parse_args()
    RAW = a.raw

    s = newsess()
    G_S = s

    if a.cmd == "doctor":
        sys.exit(cmd_doctor())

    if a.cmd == "login":
        ok = do_login(s, a.user, a.pwd)
        print("✅ 登录成功，session 已保存" if ok else "❌ 登录失败：学号或密码不正确")
        sys.exit(0 if ok else 1)
    if a.cmd == "alive":
        load_ck(s)
        ok = logged_in(s)
        print("✅ session 有效" if ok else "❌ 已失效")
        sys.exit(0 if ok else 1)
    if a.cmd == "keepalive":
        load_ck(s)
        print("OK" if keepalive(s) else "FAIL")
        sys.exit(0)

    if not ensure(s):
        print("\n❌ 无法建立会话。首次使用请先运行：jw.py login")
        sys.exit(1)

    term = a.term or a.arg
    {
        "info":         lambda: cmd_info(s),
        "grades":       lambda: cmd_grades(s, a.gpa, term, a.show_all, a.as_json),
        "watch-grades": lambda: cmd_watch_grades(s, term, a.as_json),
        "timetable":    lambda: cmd_timetable(s, term),
        "ics":          lambda: cmd_ics(s, term, a.out),
        "rooms":        lambda: cmd_rooms(s, a.term, a.week, a.day, a.period, a.building),
        "teachertable": lambda: cmd_teachertable(s, a.arg, a.term),
        "classtable":   lambda: cmd_classtable(s, a.arg, a.term),
        "exams":        lambda: cmd_exams(s, term),
        "progress":     lambda: cmd_progress(s),
        "missing":      lambda: cmd_missing(s),
        "hours":        lambda: cmd_hours(s, term),
        "calendar":     lambda: cmd_calendar(s, term),
        "page":         lambda: cmd_page(s, term),
        "plan":         lambda: cmd_plan(s, term),
        "teaching":     lambda: cmd_teaching(s, term),
        "society":      lambda: cmd_society(s),
        "textbook":     lambda: cmd_textbook(s, term),
        "eval":         lambda: cmd_eval(s),
        "eval-auto":    lambda: cmd_eval_auto(s, a.mode, a.comment, a.submit, a.save, a.dump),
        "exchange":     lambda: cmd_exchange(s),
        "notice":       lambda: cmd_notice(s, term or "公告"),
        "practice":     lambda: cmd_practice(s, term),
        "labtable":     lambda: cmd_labtable(s, term),
        "preselect":    lambda: cmd_preselect(s),
        "minor":        lambda: cmd_minor(s, term),
        "xjxx":         lambda: cmd_xjxx(s),
        "rounds":       lambda: cmd_rounds(s),
        "grab":         lambda: cmd_grab(s, a.at, a.want, a.credit, a.arg, a.kcid, a.jid, a.xk_type),
        "xklist":       lambda: cmd_xklist(s, term),
        "xkfetch":      lambda: cmd_xkfetch(s, term, a.xk_type),
        "xkresult":     lambda: cmd_xkresult(s, term),
        "xkgrab":       lambda: cmd_xkgrab(s, term, a.want, a.at, a.kcid, a.jid, a.xk_type),
    }[a.cmd]()
