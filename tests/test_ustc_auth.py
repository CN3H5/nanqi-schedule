"""test_ustc_auth.py —— 统一身份认证（CAS）入口与登录页判定。

`cas_login_url` 必须把 service 完整编码成单个参数值；登录页判定要同时覆盖
新版（id.ustc.edu.cn）与旧版（passport / login）域名，以及任意站点的
/cas/login 路径。controller 的「一键添加」入口与 course_import 的登录页
识别依赖这些判定的一致性。
"""

from __future__ import annotations

from nanqi.ustc_auth import CAS_LOGIN_URL, cas_login_url, is_login_url, looks_like_login_html


def test_cas_login_url_quotes_service():
    url = cas_login_url()
    assert url.startswith("https://id.ustc.edu.cn/cas/login?service=")
    assert "https%3A%2F%2Fjw.ustc.edu.cn%2Fucas-sso%2Flogin" in url


def test_cas_login_url_custom_service():
    url = cas_login_url("https://young.ustc.edu.cn/login")
    assert "young.ustc.edu.cn%2Flogin" in url


def test_default_entry_points_at_jw():
    assert CAS_LOGIN_URL == cas_login_url()


def test_is_login_url_covers_all_hosts():
    assert is_login_url("https://id.ustc.edu.cn/cas/login?service=x")
    assert is_login_url("https://passport.ustc.edu.cn/login?service=x")
    assert is_login_url("https://login.ustc.edu.cn/oauth/xxx")
    assert is_login_url("https://portal.example.edu/cas/login")


def test_is_login_url_negative():
    assert not is_login_url("https://jw.ustc.edu.cn/home")
    assert not is_login_url("https://young.ustc.edu.cn/login")
    assert not is_login_url("")
    assert not is_login_url(None)


def test_login_html_detection():
    assert looks_like_login_html('<form><input name="password"></form>')
    assert looks_like_login_html("<title>统一身份认证</title>")
    assert looks_like_login_html('<script src="https://id.ustc.edu.cn/static/x.js"></script>')
    assert not looks_like_login_html("<html><body><h3>我的课表</h3></body></html>")
    assert not looks_like_login_html("")
