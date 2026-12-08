r"""ustc_auth.py —— USTC 统一身份认证（CAS）的入口与登录页判定。

【借鉴来源】myustc_desktop 的统一身份验证方案：不在程序里保存任何账号密码，
而是把登录交给内置浏览器的**持久化 Cookie**（AppController.browser_profile 里
ForcePersistentCookies + 落盘存储目录），登录一次、长期有效。

【为什么入口不是教务系统本身】
科大各应用（教务、团学、邮箱……）都接在统一身份认证后面。直接打开
`jw.ustc.edu.cn/home` 时，没登录会被各应用用**自己的方式**踢到登录页；
而打开本模块的 CAS 入口则有一条标准链路：

    id.ustc.edu.cn/cas/login?service=…ucas-sso/login
      ├─ 已登录（有 CAS Cookie）→ 立刻带 ticket 回跳 service，无感直达教务
      └─ 未登录 → 显示统一登录页，输完账号密码（及验证码）后自动回跳

也就是说「统一入口」对已登录用户是直达链接，对未登录用户是登录页，两种情况
都终结在目标应用里。service 传的是教务的 `ucas-sso/login`，它消化 ticket 后
建立教务会话并进入教务系统。
"""

from __future__ import annotations

from urllib.parse import quote

__all__ = [
    "CAS_HOST",
    "LEGACY_LOGIN_HOSTS",
    "LOGIN_HOSTS",
    "JW_SSO_SERVICE",
    "JW_HOME_URL",
    "cas_login_url",
    "CAS_LOGIN_URL",
    "is_login_url",
    "looks_like_login_html",
]

#: 统一身份认证主机（新版 CAS；passport 时代的老系统跳转过来的链接仍会带老域名）。
CAS_HOST = "id.ustc.edu.cn"
#: 旧版登录域名：识别「这是登录页」时要一并覆盖，避免老入口逃过检测。
LEGACY_LOGIN_HOSTS = ("passport.ustc.edu.cn", "login.ustc.edu.cn")

LOGIN_HOSTS = (CAS_HOST,) + LEGACY_LOGIN_HOSTS

#: 教务系统的 CAS 回跳地址（service）：CAS 带着 ticket 回这里，教务自己接续登录。
JW_SSO_SERVICE = "https://jw.ustc.edu.cn/ucas-sso/login"
#: 教务系统首页（导入课表/考试的终点页面）。
JW_HOME_URL = "https://jw.ustc.edu.cn/home"


def cas_login_url(service: str = JW_SSO_SERVICE) -> str:
    """构造 CAS 统一登录入口。`service` 完整编码（CAS 要求它是单个参数值）。"""
    return f"https://{CAS_HOST}/cas/login?service={quote(service or JW_SSO_SERVICE, safe='')}"


#: 默认入口：登录后直达教务系统（「一键添加」的课表/考试都从这进）。
CAS_LOGIN_URL = cas_login_url()

_LOGIN_PATH_SIGN = "/cas/login"


def is_login_url(url: str) -> bool:
    """这个 URL 是不是登录页（CAS 各域名，或任意站点的 /cas/login 路径）。"""
    text = (url or "").lower()
    if not text:
        return False
    host = ""
    if "://" in text:
        host = text.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0]
    if host in LOGIN_HOSTS:
        return True
    return _LOGIN_PATH_SIGN in text


def looks_like_login_html(html: str) -> bool:
    """这份 HTML 是不是登录页（内容证据；与 course_import._LOGIN_SIGNS 同一来源）。"""
    lowered = (html or "").lower()
    if not lowered:
        return False
    for sign in ("统一身份认证", 'name="password"', 'id="password"', "oauth"):
        if sign.lower() in lowered:
            return True
    return any(host in lowered for host in LOGIN_HOSTS)
