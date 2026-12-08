r"""controller_import.py —— 「一键添加」（课表 / 二课 / 考试）与文本导入。

从 controller.py 拆出来的第一块（v0.7.2）。这一块**自成一体**：抓页面、判断页面
类型、走二课接口全量抓取、交给 ImportService 落库、给用户一句结果文案；除了
`store` / `importer` / `bridge` / `browser_window` 这几个既有协作者，不碰控制器的
其它状态。因此它可以整块搬走而不改变任何行为——调用方向是单向的
（controller → 这里），没有回调回头。

`AppController` 通过 `class AppController(QObject, ImportFlowMixin)` 继承这些方法，
外部调用点（bridge.py 的 IPC 白名单、main.py、测试里的 `AppController.shift_courses`）
一个字都不用改。

【仍然留在 controller.py 的东西】
    FIRST_TICK_DELAY_MS / TICK_INTERVAL_MS —— 提醒定时器的节奏，属于运行时而不是导入。
"""

from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog

from .browser import BrowserWindow, is_webengine_available
from .paths import icon_path
from .ustc_auth import CAS_LOGIN_URL

__all__ = ["ImportFlowMixin", "IMPORT_SOURCES", "IMPORT_LABELS", "erc_api_allowed"]


# 课表没写周次时，默认按整学期（18 周）展开，保证课程每周都出现。
# 「一键添加」的三个入口。考试与课表是**同一个入口**（用户确认：网址跟课表是同一个），
# 进去以后在页面上切到「考试安排」再点浏览器里那个「一键添加」即可。
# 【v0.2 起】入口改为**统一身份认证（CAS）**：未登录时显示 id.ustc.edu.cn 的统一
# 登录页，登录后自动带 ticket 回到教务系统；已登录时这条链接直接穿透回教务。
# 这样无论登录态如何，用户走的都是同一条标准链路（借鉴 myustc_desktop）。
SCHEDULE_URL = CAS_LOGIN_URL
EXAM_URL = SCHEDULE_URL
# 二课（团学活动）页面：「我报名的二课」就是一张 Ant Design 表格，无需点日期切换。
ERCOURSE_URL = "https://young.ustc.edu.cn/login/sc-wisdom-group-learning/personalInformation/mySchedule"

IMPORT_SOURCES = {
    "schedule": {"label": "课表", "url": SCHEDULE_URL},
    "ercourse": {"label": "二课", "url": ERCOURSE_URL},
    "exam": {"label": "考试", "url": EXAM_URL},
}
IMPORT_LABELS = {kind: spec["label"] for kind, spec in IMPORT_SOURCES.items()}
# 抓取页面的超时（毫秒）：runJavaScript 的回调有可能一直不回来，不能让它永远挂着。
IMPORT_CAPTURE_TIMEOUT_MS = 12000

# 二课全量抓取：接口一次只返回一天，所以按天并发拉。
# 天数是「从今天起算」，覆盖一整个学期绰绰有余；已经过去的日子不拉（反正会被丢弃）。
ERC_CRAWL_DAYS = 150
ERC_CRAWL_TIMEOUT_S = 90

#: 在**页面里**跑的二课接口抓取脚本。
#: 关键点：同源 + `credentials:'include'` 用的是浏览器里已登录的 cookie，
#: 不经过 Python 网络栈，所以不需要把任何凭据拿出来。
#: 结果写进 `window.__nanqiErc`，由 Python 侧轮询（Promise 不能通过 runJavaScript 返回）。
_ERC_CRAWL_JS = (
    "(function(){"
    # 用页面自己的 origin 拼接口地址：在团学平台上它与写死的绝对地址完全等价，
    # 但这样也可以在本地起一个假接口做端到端测试（见 tests/ui_erc_api_smoke.py）。
    "var ORIGIN=(location.origin&&location.origin.indexOf('http')===0)"
    "?location.origin:'https://young.ustc.edu.cn';"
    "var API=ORIGIN+'/login/wisdom-group-learning-bg/"
    "personal/scCalendar/getPageUserList';"
    "var DAYS=" + str(ERC_CRAWL_DAYS) + ",CONCURRENCY=6;"
    # 站点用 jeecg 的那套鉴权：axios 拦截器会从 localStorage 取 token 塞进
    # `X-Access-Token` 请求头。我们直接用 fetch，就得自己把同样的头带上，
    # 否则接口会回 401/「Token 失效」，让全量抓取白白退化成「只抓当天」。
    "function readToken(){var out='';try{"
    "for(var i=0;i<localStorage.length;i++){var k=localStorage.key(i)||'';"
    "if(!/token/i.test(k))continue;var raw=localStorage.getItem(k)||'';"
    "try{var v=JSON.parse(raw);if(v&&typeof v==='object')"
    "raw=(v.value||v.token||v.accessToken||'');}catch(e){}"
    "if(typeof raw==='string'&&raw.length>10&&raw.length<4000)out=raw;}"
    "}catch(e){}return out;}"
    "var TOKEN=readToken();"
    "var HEADERS={'Accept':'application/json'};"
    "if(TOKEN)HEADERS['X-Access-Token']=TOKEN;"
    "var today=new Date();today.setHours(0,0,0,0);"
    "var dates=[];"
    "for(var i=0;i<DAYS;i++){var d=new Date(today.getTime()+i*86400000);"
    "dates.push(d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'"
    "+String(d.getDate()).padStart(2,'0'));}"
    "var out=[],seen={},errors=0,done=0,index=0;"
    "window.__nanqiErc={done:false,records:[],progress:0,total:dates.length,errors:0,message:''};"
    "function add(r){if(!r||!r.title)return;"
    "var k=[r.title,r.startTime,r.endTime].join('|');"
    "if(!seen[k]){seen[k]=1;out.push(r);}}"
    "function finish(msg){var s=window.__nanqiErc;s.done=true;s.records=out;"
    "s.errors=errors;s.message=msg||'';}"
    "function next(){"
    "if(index>=dates.length){"
    "finish(errors>=dates.length?'接口全部失败（可能没登录）':'');return;}"
    "var batch=[];"
    "for(var b=0;b<CONCURRENCY&&index<dates.length;b++,index++)batch.push(dates[index]);"
    "var pending=batch.length;"
    "batch.forEach(function(day){"
    "var url=API+'?now='+day+'&pageNo=1&pageSize=100';"
    "fetch(url,{credentials:'include',headers:HEADERS})"
    ".then(function(r){return r.json();})"
    ".then(function(json){var res=json&&(json.result||json.data);"
    "var recs=res&&(res.records||res.list||res.rows);"
    "if(Array.isArray(recs))recs.forEach(add);else errors++;})"
    ".catch(function(){errors++;})"
    ".then(function(){done++;window.__nanqiErc.progress=done;"
    "window.__nanqiErc.errors=errors;"
    "if(--pending===0)next();});});}"
    "next();return 'started';})()"
)

#: 只读进度/结果（done 之后才带 records，避免每 250ms 传一大堆 JSON）。
_ERC_CRAWL_READ_JS = (
    "(function(){var s=window.__nanqiErc;"
    "if(!s)return JSON.stringify({done:false,progress:0});"
    "if(!s.done)return JSON.stringify({done:false,progress:s.progress||0,total:s.total||0,"
    "errors:s.errors||0});"
    "return JSON.stringify({done:true,progress:s.progress||0,total:s.total||0,"
    "errors:s.errors||0,message:s.message||'',records:s.records||[]});})()"
)

# 抓取脚本：顶层文档 + 所有同源 iframe 的 outerHTML，用注释标记来源。
# 解析器对多份文档拼接是宽容的（HTMLParser 会继续往下读）。
_CAPTURE_PAGE_JS = (
    "(function(){"
    "function dump(doc, path){"
    "var out='<!--FRAME:'+path+'-->';"
    "out += doc && doc.documentElement ? doc.documentElement.outerHTML : '';"
    "try{var frames=doc.querySelectorAll('iframe,frame');"
    "for(var i=0;i<frames.length;i++){"
    "try{var inner=frames[i].contentDocument;"
    "if(inner&&inner.documentElement){out+=dump(inner, path+'/'+i);}}catch(e){}"
    "}}catch(e){}"
    "return out;}"
    "return dump(document,'top');})()"
)

# 结构化抓取脚本（借鉴 myustc_desktop 的 EXTRACT_JS，并扩展到同源 iframe）：
# 在页面里按「视觉坐标」抽课表——找到「周一～周日」的列锚点与「第 N-M 节」的行锚点，
# 把附近带周次的文本块连同 (day,start,end) 坐标带回；表格按 colspan/rowspan 原样带回。
# 这是 HTML 解析都认不出课表时的**兜底通路**：只要页面「看起来」是课表，
# 几何位置就能还原结构，不依赖任何特定 DOM 类名。
_CAPTURE_PAYLOAD_JS = (
    "(function(){"
    "function vis(el){if(!el||!el.getBoundingClientRect)return false;"
    "var r=el.getBoundingClientRect();if(r.width<6||r.height<6)return false;"
    "var s=getComputedStyle(el);return s.display!=='none'&&s.visibility!=='hidden'"
    "&&parseFloat(s.opacity||'1')>0.05;}"
    "function norm(t){return (t||'').replace(/\\r/g,'\\n')"
    ".replace(/[ \\t\\u00a0]+/g,' ').replace(/ *\\n */g,'\\n')"
    ".replace(/\\n{2,}/g,'\\n').trim();}"
    "function ownText(el){return norm(el.innerText||el.textContent||'');}"
    "var DAY_RE=/^(周|星期|礼拜)\\s*([一二三四五六日天])$/;"
    "var DAYMAP={'一':1,'二':2,'三':3,'四':4,'五':5,'六':6,'日':7,'天':7};"
    "function dayNum(t){var m=DAY_RE.exec(t);if(!m)return 0;return DAYMAP[m[2]]||0;}"
    "var PERIOD_RE=/^第?\\s*(\\d{1,2})\\s*(?:[-~至]\\s*(\\d{1,2}))?\\s*[节讲课]$/;"
    "function extractDoc(doc){"
    "if(!doc||!doc.body)return {blocks:[],tables:[],text:''};"
    "var all=doc.querySelectorAll('body *');var dayAnchors=[],periodAnchors=[];"
    "for(var i=0;i<all.length;i++){var el=all[i];"
    "if(el.children.length>1)continue;var t=ownText(el);"
    "if(!t||t.length>8)continue;var r=el.getBoundingClientRect();"
    "if(r.width<4||r.height<4)continue;"
    "var d=dayNum(t);if(d){dayAnchors.push({day:d,x:r.left+r.width/2,y:r.top+r.height/2});continue;}"
    "var pm=PERIOD_RE.exec(t);"
    "if(pm){periodAnchors.push({start:parseInt(pm[1],10),end:parseInt(pm[2]||pm[1],10),y:r.top+r.height/2});}}"
    "function nearest(list,key,val){var best=null,bd=1e9;"
    "for(var i=0;i<list.length;i++){var dd=Math.abs(list[i][key]-val);"
    "if(dd<bd){bd=dd;best=list[i];}}return best;}"
    "var WEEK_RE=/(\\d{1,2})\\s*[-~至]\\s*(\\d{1,2})\\s*周|第\\s*\\d{1,2}\\s*[-~至]\\s*\\d{1,2}\\s*周|\\d{1,2}\\s*周(?:[（(]?[单双][)）]?)/;"
    "var cands=[];"
    "for(var j=0;j<all.length;j++){var e=all[j];if(!vis(e))continue;"
    "if(e.children.length>6)continue;var txt=ownText(e);"
    "if(!txt||txt.length>260)continue;if(!WEEK_RE.test(txt))continue;"
    "cands.push({el:e,text:txt,r:e.getBoundingClientRect()});}"
    "cands=cands.filter(function(c){for(var k=0;k<cands.length;k++){"
    "var o=cands[k];if(o.el!==c.el&&c.el.contains(o.el))return false;}return true;});"
    "var seen={},blocks=[];"
    "for(var m2=0;m2<cands.length;m2++){var c=cands[m2];"
    "var key=c.text+'@'+Math.round(c.r.left)+','+Math.round(c.r.top);"
    "if(seen[key])continue;seen[key]=1;"
    "var dayA=nearest(dayAnchors,'x',c.r.left+c.r.width/2);"
    "var pStart=nearest(periodAnchors,'y',c.r.top+4);"
    "var pEnd=nearest(periodAnchors,'y',c.r.bottom-4);"
    "blocks.push({text:c.text,day:dayA?dayA.day:0,start:pStart?pStart.start:0,"
    "end:pEnd?pEnd.end:(pStart?pStart.start:0)});}"
    "var tables=[];var tEls=doc.querySelectorAll('table');"
    "for(var n=0;n<tEls.length&&n<12;n++){var tb=tEls[n];if(!vis(tb))continue;"
    "var rows=[];var trs=tb.querySelectorAll('tr');"
    "for(var a=0;a<trs.length&&a<80;a++){var cells=[];"
    "var tds=trs[a].querySelectorAll('th,td');"
    "for(var b=0;b<tds.length&&b<30;b++){cells.push({text:ownText(tds[b]).slice(0,300),"
    "colspan:tds[b].colSpan||1,rowspan:tds[b].rowSpan||1,head:tds[b].tagName==='TH'});}"
    "if(cells.length)rows.push(cells);}"
    "if(rows.length>=2)tables.push({rows:rows});}"
    "return {blocks:blocks,tables:tables,text:norm(doc.body.innerText||'').slice(0,30000)};}"
    "var out={blocks:[],tables:[],text:''};"
    "function walk(doc){"
    "try{var r=extractDoc(doc);out.blocks=out.blocks.concat(r.blocks);"
    "out.tables=out.tables.concat(r.tables);if(!out.text)out.text=r.text;}catch(e){}"
    "try{var frames=doc.querySelectorAll('iframe,frame');"
    "for(var i=0;i<frames.length;i++){try{var inner=frames[i].contentDocument;"
    "if(inner&&inner.documentElement)walk(inner);}catch(e){}}}catch(e){}}"
    "walk(document);"
    "return JSON.stringify({blocks:out.blocks.slice(0,400),"
    "tables:out.tables.slice(0,12),text:out.text.slice(0,30000)});})()"
)

#: 允许走「二课接口全量抓取」的站点。生产上只有团学平台；
#: 测试可以用 `NANQI_ERC_API_HOSTS=127.0.0.1` 追加（见 tests/ui_erc_api_smoke.py），
#: 这样就能对着本地假接口把整条链路跑一遍，而不必登录真实站点。
ERC_API_HOSTS = ("young.ustc.edu.cn",)


def erc_api_allowed(url: str) -> bool:
    text = (url or "").lower()
    host = ""
    if "://" in text:
        host = text.split("://", 1)[1].split("/", 1)[0]
    extra = os.environ.get("NANQI_ERC_API_HOSTS", "")
    hosts = list(ERC_API_HOSTS) + [item.strip().lower() for item in extra.split(",") if item.strip()]
    return any(item and host.split(":", 1)[0] == item for item in hosts)


class ImportFlowMixin:
    """「一键添加」与文本导入（宿主须提供 store / importer / bridge / browser_window）。"""

    # ============================================== 一键添加（课表 / 二课 / 考试）

    def start_import(self, kind: str = "schedule") -> bool:
        """「一键添加」：打开对应页面，并在浏览器右下角挂「一键添加」浮动按钮。

        【为什么合并成一个入口】
        以前是两个按钮（一键添加课表 / 一键添加二课），用户得先选对按钮，选错了就白点。
        现在主界面只有一个「一键添加」，点开让你选**这次要加什么**（课表 / 二课 / 考试），
        选完直接跳到对应页面；而浏览器里那个浮动按钮是**通用**的——它会自己判断
        当前页面是课表、二课还是考试（`course_import.describe_page` 的 `import` 字段），
        所以哪怕你先打开了课表页再点「二课」，也不会导错。
        """
        spec = IMPORT_SOURCES.get(str(kind or "").strip().lower())
        if spec is None:
            raise ValueError("不支持的导入类型（只支持课表 / 二课 / 考试）")
        if not is_webengine_available():
            self.bridge.emit_error("内置浏览器组件不可用，无法抓取页面")
            return False
        if self.browser_window is None:
            self.browser_window = BrowserWindow(
                profile=self.browser_profile(),
                icon_path=str(icon_path()),
            )
        window = self.browser_window
        window.open_url(spec["url"])
        window.hide_import_result()
        window.set_course_import_mode(True, self._grab_import_page, label="一键添加")
        self._import_busy = False
        # 记住用户这次选的是哪一类：页面上往往同时挂着课表和考试的框架，
        # 「他想要什么」是比「页面看起来像什么」更强的证据（见 describe_page 的 prefer）。
        self._import_prefer = str(kind or "").strip().lower()
        return True



    def _show_import_result(self, message: str, ok: bool = True, seconds: int = 9) -> None:
        """把导入结果告诉用户——**非模态**浮层，不会出现关不掉的窗口。"""
        window = self.browser_window
        if window is not None:
            try:
                window.show_import_result(message, ok=ok, seconds=seconds)
                return
            except Exception:  # noqa: BLE001
                pass
        if not ok:
            self.bridge.emit_error(message)

    def _schedule_browser_autoclose(self, seconds: int = 5) -> None:
        """导入成功后自动关闭浏览器窗口：结果浮层停留几秒，然后清场收工。

        【为什么延时而不是立即关】「已导入 N 项」的文案显示在浏览器窗口顶部，
        立即关窗用户什么都看不到。延时期间若用户又开始了一轮导入（浮动按钮
        重新出现），就跳过这次清场——绝不把用户正用着的窗口关掉。
        【为什么先关掉导入模式】浮动按钮只在导入模式下显示；成功那一刻任务
        已经完成，留着它既多余，又会让「有没有新一轮导入」的判断失真——
        按钮可见就等于「有人正在用导入」，这条语义要在这时立即恢复。
        """
        window = self.browser_window
        if window is not None:
            try:
                window.set_course_import_mode(False)
            except Exception:  # noqa: BLE001
                pass
        QTimer.singleShot(int(seconds * 1000) + 200, self._auto_close_browser_window)

    def _auto_close_browser_window(self) -> None:
        window = self.browser_window
        if window is None:
            return
        if getattr(self, "_import_busy", False) or window.course_btn.isVisible():
            return
        window.clear_and_hide()

    def _grab_import_page(self) -> None:
        """浮动按钮点击：抓当前页（含同源 iframe）→ 判断页面类型 → 分派导入。

        三件事保证这个按钮「点了就一定有反应」：
          1. **重入锁**：上一轮还没回来时再点，只提示不叠加（用户连点很常见）；
          2. **超时兜底**：`runJavaScript` 的回调有可能一直不回来（页面正在导航、
             渲染进程还没起来），12 秒没回应就复位并提示，不让按钮永远「死」着；
          3. **非模态反馈**：结果走窗口内的浮层，绝不在脚本回调里弹模态对话框。
        """
        window = self.browser_window
        tab = window.browser.current_tab() if window else None
        page = tab.web_view.page() if tab and tab.web_view else None
        if page is None:
            self._show_import_result("请先在内置浏览器里打开要导入的页面。", ok=False)
            return
        if getattr(self, "_import_busy", False):
            self._show_import_result("上一次导入还在进行，请稍等一下再点。", ok=False)
            return

        self._import_busy = True
        # 每次点击重置「二课接口已试过」的标记：一次点击内只允许试一次接口。
        self._erc_api_attempted = False
        page_url = page.url().toString()
        finished = {"done": False}

        def on_timeout() -> None:
            if finished["done"]:
                return
            finished["done"] = True
            self._import_busy = False
            self._show_import_result(
                "页面没有响应（可能还在加载）。等页面显示完整后再点一次。", ok=False
            )

        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(on_timeout)
        timer.start(IMPORT_CAPTURE_TIMEOUT_MS)

        def run_import(html, payload) -> None:
            finished["done"] = True
            timer.stop()
            self._import_busy = False
            try:
                self._import_from_html(
                    html or "",
                    url=page_url,
                    prefer=getattr(self, "_import_prefer", ""),
                    payload=payload,
                )
            except Exception as error:  # noqa: BLE001 - 导入失败必须说出来，不能静默
                self._show_import_result("导入失败：" + str(error), ok=False)
                self.bridge.emit_error("导入失败：" + str(error))

        def handle_html(html) -> None:
            if finished["done"]:
                return
            # 【两段抓取】先抓整页 HTML（主解析通路），紧接着抓结构化 payload
            # （几何坐标 + 展平表格，兜底通路）。payload 抓不到时只用 HTML 继续。
            try:
                page.runJavaScript(_CAPTURE_PAYLOAD_JS, handle_payload)
            except Exception:  # noqa: BLE001 - 页面恰好被关掉等极端情况：别卡住按钮
                run_import(html, None)

        def handle_payload(raw) -> None:
            if finished["done"]:
                return
            payload = {}
            if isinstance(raw, str) and raw:
                try:
                    import json as _json

                    payload = _json.loads(raw) or {}
                except ValueError:
                    payload = {}
            run_import(html_holder["html"], payload)

        html_holder: dict = {"html": ""}

        def handle_html_entry(html) -> None:
            if finished["done"]:
                return
            html_holder["html"] = html or ""
            handle_html(html_holder["html"])

        # 【关键】不能用 page.toHtml()：它只返回**顶层文档**。教务系统的课表常常
        # 嵌在 iframe 里（有的还套两层），只抓顶层就会「明明看得见、就是认不出」。
        # 这里递归把顶层与所有同源 iframe 的 HTML 拼在一起，用注释标记来源，
        # 解析器对多份文档拼接是宽容的（HTMLParser 会继续往下读）。
        page.runJavaScript(_CAPTURE_PAGE_JS, handle_html_entry)

    # ---------------------------------------------------------- 二课：全量抓取

    def _start_ercourse_crawl(self, page, page_url: str, fallback_html: str) -> None:
        """走页面自己的接口，把**整个学期**的二课一次拉全。

        【为什么不能靠抓当前页的表格】
        团学平台的「我的日程」是**按所选日期过滤**的——抓一次页面只能得到那一天的行
        （用户实测：只点某天再点「一键添加」才有内容）。它前端里有现成接口：
            /personal/scCalendar/getPageUserList?now=YYYY-MM-DD&pageNo=1&pageSize=100
        所以这里在页面里按天并发调这个接口（同源、带登录 cookie），把结果汇总回来。
        接口不可用（改版/未登录）时自动退回「抓当前页表格」，只导入当前这一天。
        """
        self._import_busy = True
        self._erc_api_attempted = True
        self._erc_api_state = {"deadline": time.monotonic() + ERC_CRAWL_TIMEOUT_S}
        self._show_import_result("正在读取二课日程（0 / %d 天）…" % ERC_CRAWL_DAYS, seconds=120)

        def poll() -> None:
            if not self._import_busy:
                return
            if time.monotonic() > self._erc_api_state["deadline"]:
                self._finish_erc_crawl(None, page, page_url, fallback_html, "接口超时")
                return
            try:
                page.runJavaScript(_ERC_CRAWL_READ_JS, on_state)
            except Exception:  # noqa: BLE001 - 页面被关掉/渲染进程没了：别让按钮永远卡住
                self._finish_erc_crawl(None, page, page_url, fallback_html, "页面已关闭")

        def on_state(raw) -> None:
            if not self._import_busy:
                return
            payload = {}
            if isinstance(raw, str) and raw:
                try:
                    import json as _json

                    payload = _json.loads(raw) or {}
                except ValueError:
                    payload = {}
            if payload.get("done"):
                records = payload.get("records") or []
                self._finish_erc_crawl(records, page, page_url, fallback_html, payload.get("message") or "")
                return
            total = payload.get("total") or ERC_CRAWL_DAYS
            done = payload.get("progress") or 0
            self._show_import_result(
                f"正在读取二课日程（{done} / {total} 天）…", seconds=120
            )
            self._erc_timer.start(250)

        self._erc_timer = QTimer(self)
        self._erc_timer.setSingleShot(True)
        self._erc_timer.timeout.connect(poll)
        page.runJavaScript(_ERC_CRAWL_JS, lambda _started: self._erc_timer.start(300))

    def _finish_erc_crawl(self, records, page, page_url: str, fallback_html: str, message: str) -> None:
        from .course_erc import parse_erc_api_records

        try:
            self._erc_timer.stop()
        except Exception:  # noqa: BLE001
            pass
        items = parse_erc_api_records(records or [])
        if not items:
            # 接口没给东西（没登录 / 站点改版）：退回「抓当前页表格」，并说清楚只覆盖当天。
            self._import_busy = False
            from .course_erc import parse_ercourse

            day_items = parse_ercourse(fallback_html)
            if not day_items:
                self._show_import_result(
                    "没能从二课页面读到日程（接口和表格都没数据）。"
                    "请确认已登录、并且「我的日程」里能看到记录。"
                    + (f"（{message}）" if message else ""),
                    ok=False,
                )
                return
            created = self.importer._create_ercourse_tasks(day_items)
            replaced = getattr(self.importer, "_last_import_replaced", 0)
            skipped = self.importer._last_import_skipped
            tail = ""
            if replaced:
                tail += f"，刷新旧日程 {replaced} 项"
            if skipped:
                tail += f"，跳过已过期 {skipped} 项"
            self._show_import_result(
                f"接口不可用，只导入了当前选中日期的 {created} 项二课{tail}。"
                "（想在浏览器里看到全部，请确认已登录后重试）",
                ok=False,
            )
            return

        self._import_busy = False
        created = self.importer._create_ercourse_tasks(items)
        replaced = getattr(self.importer, "_last_import_replaced", 0)
        skipped = self.importer._last_import_skipped
        detail = ""
        if replaced:
            detail += f"，刷新旧日程 {replaced} 项"
        if skipped:
            detail += f"，跳过已过期 {skipped} 项"
        self._show_import_result(
            f"已导入 {created} 项二课日程（共读到 {len(items)} 条{detail}）。"
        )
        self._schedule_browser_autoclose()

    def _import_from_html(
        self, html: str, url: str = "", prefer: str = "", payload: dict | None = None
    ) -> None:
        """把抓到的整页 HTML 按「它到底是什么页面」导入，并给出结果文案。

        【三级解析链（v0.2 起）】
        课表/考试先走结构化解析（course_jw / course_exam），认不出时用抓取阶段
        顺带带回的结构化 payload（几何坐标 + 展平表格，见 _CAPTURE_PAYLOAD_JS）
        走 course_fallback 兜底；两级都空才报失败，并提示「文本 / 日历导入」入口。
        """
        from .course_import import describe_page

        report = describe_page(html, url=url, prefer=prefer)
        kind = report.get("import") or ""
        label = IMPORT_LABELS.get(kind, "页面")

        from .jsjson import dumps
        diagnostic = {"kind": kind or "unknown", "htmlBytes": len(html.encode("utf-8")), "at": datetime.now().isoformat(timespec="seconds")}
        (Path(self.store.data_dir) / "import-diagnostic.json").write_text(dumps(diagnostic), encoding="utf-8")

        if not kind:
            self._show_import_result(report["hint"], ok=False)
            return

        if kind == "schedule":
            from .course_import import parse_course_html, semester_start_from_html

            courses = parse_course_html(html)
            if not courses and payload:
                from .course_fallback import courses_from_payload

                courses = courses_from_payload(payload)
            if not courses:
                self._show_import_result(
                    "识别到课表页面，但没能取出课程。" + report["hint"]
                    + "\n也可以用主界面「一键添加」里的「文本 / 日历」入口，"
                    "直接选课表文本或 .ics 文件导入。",
                    ok=False,
                )
                return
            # 教务课表页自带「起始日期」锚点（<span id="startDate">），按它定第 1 周
            # 比「本周一 = 第 1 周」的猜测准——学期中途导入时，猜测会把全部周次整体算错。
            semester_start = semester_start_from_html(html) or self._resolve_semester_start()
            created = self.importer._create_course_tasks(courses, semester_start)
            skipped = self.importer._last_import_skipped
            replaced = getattr(self.importer, "_last_import_replaced", 0)
            detail = f"，跳过已过期 {skipped} 项" if skipped else ""
            if replaced:
                detail = f"，刷新旧日程 {replaced} 项" + detail
            self._show_import_result(
                f"已导入 {created} 项课程日程（来自 {len(courses)} 个上课时段{detail}）。"
                ""
            )
            self._schedule_browser_autoclose()
            return

        if kind == "ercourse":
            # 二课页面是「按日期过滤」的：先走接口拉全量，接口不行才用这份 HTML 里那一天。
            # 只在团学平台（有那个接口）上才尝试，别的站点白白打 150 个请求没有意义。
            if not getattr(self, "_erc_api_attempted", False) and erc_api_allowed(url):
                window = self.browser_window
                tab = window.browser.current_tab() if window else None
                page = tab.web_view.page() if tab and tab.web_view else None
                if page is not None:
                    self._start_ercourse_crawl(page, url, html)
                    return
            from .course_erc import parse_ercourse

            items = parse_ercourse(html)
            if not items:
                self._show_import_result("识别到二课页面，但没能取出记录。", ok=False)
                return
            created = self.importer._create_ercourse_tasks(items)
            replaced = getattr(self.importer, "_last_import_replaced", 0)
            detail = f"，刷新旧日程 {replaced} 项" if replaced else ""
            if not created:
                detail += "（没有可新增的条目）"
            self._show_import_result(
                f"已导入 {created} 项二课日程{detail}。"
            )
            self._schedule_browser_autoclose()
            return

        if kind == "exam":
            from .course_exam import parse_exam_html

            items = parse_exam_html(html)
            if not items and payload:
                from .course_fallback import exams_from_payload

                items = exams_from_payload(payload)
            if not items:
                self._show_import_result(
                    "识别到考试页面，但没能取出考试安排（可能时间列是「第 N 周」这种相对写法）。"
                    "请检查页面中的日期和时间，或用主界面「一键添加」里的「文本 / 日历」入口。",
                    ok=False,
                )
                return
            created = self.importer._create_exam_tasks(items)
            replaced = getattr(self.importer, "_last_import_replaced", 0)
            skipped = self.importer._last_import_skipped
            detail = ""
            if replaced:
                detail += f"，刷新旧日程 {replaced} 项"
            if skipped:
                detail += f"，跳过已过期 {skipped} 项"
            if not created:
                detail += "（没有可新增的条目）"
            self._show_import_result(
                f"已导入 {created} 项考试日程{detail}。"
            )
            self._schedule_browser_autoclose()
            return

        self._show_import_result(report["hint"], ok=False)




    def import_from_text(self) -> dict:
        """主界面「文本 / 日历」导入：选课表文本或 .ics 日历文件，离线解析导入。

        【为什么有这个入口】浏览器抓取是主通路，但它要求「页面本身能被认出来」。
        借鉴 myustc_desktop 的兜底思路：解析彻底失败时，让用户把数据直接拿过来
        ——教务系统导出的 .ics、或从课表页面全选复制存下来的文本，都能导入，
        且全程不需要登录教务。
        """
        parent = self.main_window
        path, _selected = QFileDialog.getOpenFileName(
            parent,
            "选择课表文本或 ICS 日历文件",
            "",
            "课表 / 日历文件 (*.ics *.txt *.md);;所有文件 (*)",
        )
        if not path:
            return {"ok": False, "message": "", "created": 0}
        try:
            content = Path(path).read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            # Windows 记事本等工具导出的中文文本常是 GBK 编码
            try:
                content = Path(path).read_text(encoding="gbk")
            except (OSError, UnicodeDecodeError) as error:
                raise ValueError(f"读取文件失败：{error}") from None
        except OSError as error:
            raise ValueError(f"读取文件失败：{error}") from None
        from .course_fallback import courses_from_text, parse_ics

        head = content[:2000].upper()
        if "BEGIN:VCALENDAR" in head or "BEGIN:VEVENT" in content.upper():
            courses, exams = parse_ics(content)
        else:
            courses = courses_from_text(content)
            exams = []
        if not courses and not exams:
            return {
                "ok": False,
                "message": "没能从文件里认出课程或考试：请确认是课表文本（含「周次/节次」"
                "字样）或 .ics 日历文件。",
                "created": 0,
            }
        created = 0
        skipped = 0
        if courses:
            created += self.importer._create_course_tasks(courses, self._resolve_semester_start())
            skipped += self.importer._last_import_skipped
        if exams:
            created += self.importer._create_exam_tasks(exams)
            skipped += self.importer._last_import_skipped
        detail = f"，跳过已过期 {skipped} 项" if skipped else ""
        return {
            "ok": True,
            "message": f"已导入 {created} 项日程{detail}"
            f"（来自 {len(courses)} 个课程时段、{len(exams)} 场考试）。",
            "created": created,
        }

    def _resolve_semester_start(self):
        """兜底用的「第一周周一」猜测——**不再弹对话框让用户确认**。

        课表 HTML 导入的主通路会先试 `semester_start_from_html()`（页面自带的
        「起始日期」锚点）；认不出锚点才落到这里：默认取**本周周一**作为第 1 周，
        这样导入的课程立刻落在当前这一周的日历里，用户马上能看到结果；
        若与实际教学周不符，后面可以整体平移（`shift_courses`），而不是在导入时卡住他。
        """
        from datetime import date, timedelta

        today = date.today()
        return today - timedelta(days=today.weekday())


    def shift_courses(self, days) -> dict:
        """把**课程**日程整体平移 N 天，用来对齐真实教学周。

        【为什么需要它】
        课表 HTML 里通常没有「学期第一周是哪天」，导入时默认把**本周周一**当第 1 周。
        如果实际教学周不是这样，整学期的课就会整体错位。与其让用户在导入时回答一个
        他多半也不知道的问题（旧版的「第一周周一」对话框就是这么被否掉的），
        不如导完之后让他用真实课表一对，错多少天就用这个按钮挪多少天。

        只动 `category == "course"` 的计划：二课的日期是**确定的某一天**（团学活动那天），
        平移它会凭空造出错误日程，所以排除。
        """
        from datetime import timedelta

        try:
            offset = int(days)
        except (TypeError, ValueError):
            raise ValueError("平移天数必须是整数") from None
        if offset == 0:
            return {**self.store.snapshot(), "shiftedCourses": 0}
        if abs(offset) > 365:
            raise ValueError("平移天数不能超过 365 天")
        delta = timedelta(days=offset)

        def mutate(next_state: dict) -> None:
            holder["moved"] = 0
            for task in next_state["tasks"]:
                if task.get("category") != "course":
                    continue
                try:
                    current = datetime.strptime(task["date"], "%Y-%m-%d")
                except (KeyError, TypeError, ValueError):
                    continue
                task["date"] = (current + delta).strftime("%Y-%m-%d")
                holder["moved"] += 1

        holder: dict[str, int] = {"moved": 0}
        result = self.store.change(mutate)
        return {**result, "shiftedCourses": holder["moved"]}
