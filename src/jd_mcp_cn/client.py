"""京东消费者订单只读客户端。

原理：京东网页版订单页是前端应用，数据走 api.m.jd.com 网关
functionId=pcorder_center_list（2026-12-21 真实账号实测）。
登录 cookie 为 .jd.com 域完整 cookie（含 thor/flash/pin 等，
新版登录无 pt_key/pt_pin）。
凭证存 ~/.jd-cn/auth.json（0600），可用 JD_AUTH_FILE 覆盖。
全程只读 GET，不下单、不支付、不改账号。
"""

import html as html_mod
import json
import os
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ORDER_LIST_URL = "https://order.jd.com/center/list.action"
API_URL = "https://api.m.jd.com/client.action"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

# 时间范围 d 参数（网页版订单页下拉框；具体年份档位随年份滚动，未逐项实测）
TIME_RANGES = {"recent_3m": "1", "this_year": "2", "last_year": "3"}
# 状态 s 参数（4096=全部订单为网页默认；其余为常见取值，未逐项实测）
STATUSES = {"all": "4096", "wait_pay": "1", "wait_receive": "2"}

IMPORT_HINT = (
    "未导入京东登录 cookie 或 cookie 已失效。请在自己已登录京东的 Chrome 里"
    "导出 .jd.com 域的完整 cookie（完整 cookie，含 thor/flash/pin 等），"
    "用 jd-import-auth 导入后重试。导出方法见 README.md。"
)


class AuthError(Exception):
    pass


def auth_path() -> Path:
    return Path(os.environ.get("JD_AUTH_FILE", "~/.jd-cn/auth.json")).expanduser()


def save_auth(data: dict) -> None:
    p = auth_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.chmod(p, 0o600)


def load_auth() -> dict:
    p = auth_path()
    if not p.exists():
        raise AuthError(IMPORT_HINT)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise AuthError(f"凭证文件损坏（{e}）。{IMPORT_HINT}")
    if not data.get("cookie"):
        raise AuthError(IMPORT_HINT)
    return data


def parse_cookie_input(text: str) -> str:
    """接受三种导出格式：cookie 字符串 / JSON 数组（浏览器插件导出）/ JSON 对象。"""
    text = text.strip()
    if text.startswith("["):
        items = json.loads(text)
        pairs = [f"{i['name']}={i['value']}" for i in items
                 if isinstance(i, dict) and i.get("name") and "jd.com" in (i.get("domain") or "jd.com")]
        if not pairs:
            raise ValueError("JSON 数组里没有 jd.com 域的 cookie")
        return "; ".join(pairs)
    if text.startswith("{"):
        data = json.loads(text)
        if data.get("cookie"):
            return data["cookie"]
        pairs = [f"{k}={v}" for k, v in data.items() if isinstance(v, str)]
        if pairs:
            return "; ".join(pairs)
        raise ValueError("JSON 对象里没有 cookie 字段")
    return text


def cookie_names(cookie: str):
    return [p.split("=", 1)[0].strip() for p in cookie.split(";") if "=" in p]


def auth_status() -> dict:
    p = auth_path()
    if not p.exists():
        return {"imported": False, "path": str(p), "hint": IMPORT_HINT}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"imported": False, "path": str(p), "hint": "凭证文件损坏，请重新导入。"}
    names = cookie_names(data.get("cookie", ""))
    return {
        "imported": bool(data.get("cookie")),
        "path": str(p),
        "has_thor": "thor" in names,
        "has_pin": "pin" in names,
        "cookie_count": len(names),
    }


def _api(function_id: str, body: dict, cookie: str):
    params = {"functionId": function_id, "source": "pc_order_center",
              "appid": "order-jd-com", "client": "pc",
              "clientVersion": "1.0.0", "loginType": "3"}
    url = API_URL + "?" + urllib.parse.urlencode(params)
    data = urllib.parse.urlencode({"body": json.dumps(body)}).encode()
    req = urllib.request.Request(url, data=data, headers={
        "User-Agent": UA, "Cookie": cookie,
        "Referer": ORDER_LIST_URL, "Origin": "https://order.jd.com",
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    try:
        with urllib.request.urlopen(req, timeout=20,
                                    context=ssl.create_default_context()) as r:
            text = r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        raise AuthError(f"京东返回 HTTP {e.code}，cookie 可能已失效或触发风控。{IMPORT_HINT}")
    except OSError as e:
        raise AuthError(f"请求京东失败：{e}")
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        raise AuthError(f"京东返回非 JSON（可能被风控拦截）。{IMPORT_HINT}")
    if not result.get("success"):
        raise AuthError(f"京东接口返回失败：{result.get('echo') or result.get('code')}。{IMPORT_HINT}")
    return result


def summarize_order(o: dict) -> dict:
    pay = o.get("itemPayInfo") or {}
    return {
        "order_id": o.get("orderId"),
        "time": o.get("dateSubmit"),
        "amount": pay.get("shouldPay"),
        "status": (o.get("statusInfo") or {}).get("orderStateName"),
        "shop": (o.get("shopInfo") or {}).get("shopName"),
        "shipment": o.get("shipmentTypeName"),
        "goods": [{"name": w.get("name"), "num": w.get("num"),
                   "product_id": w.get("productId")} for w in o.get("wareList") or []],
    }


def list_orders(page: int = 1, time_range: str = "recent_3m", status: str = "all", raw: bool = False):
    auth = load_auth()
    body = {"page": page,
            "d": int(TIME_RANGES.get(time_range, time_range)),
            "s": int(STATUSES.get(status, status))}
    result = _api("pcorder_center_list", body, auth["cookie"])
    if raw:
        return result
    data = result.get("data") or {}
    orders = [summarize_order(o) for o in data.get("orderList") or []]
    return {"page": page, "time_range": time_range, "status": status,
            "total": data.get("totalNum"), "count": len(orders), "orders": orders}


def get_order_detail(order_id: str, raw: bool = False):
    """用订单搜索接口按订单号查（pcorder_center_search）。"""
    auth = load_auth()
    result = _api("pcorder_center_search",
                  {"keyword": order_id, "page": 1, "source": "pc_order_center"},
                  auth["cookie"])
    if raw:
        return result
    data = result.get("data") or {}
    orders = [summarize_order(o) for o in data.get("orderList") or []
              if str(o.get("orderId")) == str(order_id)]
    return {"order_id": order_id, "found": bool(orders),
            "order": orders[0] if orders else None}
