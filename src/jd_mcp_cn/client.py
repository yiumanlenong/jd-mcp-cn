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

# 时间范围 d 参数（2026-12-21 实测：1=近3个月、2=今年内、往年直接传年份数字如 2025）
TIME_RANGES = {"recent_3m": "1", "this_year": "2"}
# 状态 s 参数（2026-12-21 实测订单页 JS 定义并逐项验证）
STATUSES = {"all": "4096", "wait_pay": "1", "wait_receive": "128",
            "completed": "1024", "cancelled": "-1"}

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
        "Accept-Encoding": "identity",
    })
    try:
        with urllib.request.urlopen(req, timeout=20,
                                    context=ssl.create_default_context()) as r:
            try:
                raw = r.read()
            except Exception as e:  # IncompleteRead: use partial body
                raw = getattr(e, "partial", b"") or b""
            text = raw.decode("utf-8", "ignore")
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
    if time_range == "last_year":
        import datetime
        time_range = str(datetime.date.today().year - 1)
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


def _get_html(url: str, cookie: str, referer: str = None) -> str:
    headers = {"User-Agent": UA, "Cookie": cookie,
               "Accept-Language": "zh-CN,zh;q=0.9"}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20,
                                    context=ssl.create_default_context()) as r:
            final = r.geturl()
            raw = r.read()
    except (urllib.error.HTTPError, OSError) as e:
        raise AuthError(f"请求京东失败：{e}。{IMPORT_HINT}")
    if "passport.jd.com" in final:
        raise AuthError(f"京东跳转登录页，cookie 已失效。{IMPORT_HINT}")
    return raw.decode("utf-8", "ignore")


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_mod.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def list_cart(raw: bool = False):
    """购物车只读查看（pcCart_jc_getCurrentCart，2026-12-21 实测无签名可调）。"""
    auth = load_auth()
    params = {"functionId": "pcCart_jc_getCurrentCart", "appid": "JDC_mall_cart",
              "client": "pc", "clientVersion": "1.0.0", "loginType": "3"}
    url = API_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=b"{}", headers={
        "User-Agent": UA, "Cookie": auth["cookie"],
        "Referer": "https://cart.jd.com/", "Origin": "https://cart.jd.com",
        "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20,
                                    context=ssl.create_default_context()) as r:
            result = json.loads(r.read().decode("utf-8", "ignore"))
    except (urllib.error.HTTPError, OSError, json.JSONDecodeError) as e:
        raise AuthError(f"请求京东购物车失败：{e}。{IMPORT_HINT}")
    if raw:
        return result
    if not result.get("success"):
        raise AuthError(f"京东购物车接口返回失败：{result.get('message') or result.get('code')}。{IMPORT_HINT}")
    info = (result.get("resultData") or {}).get("cartInfo") or {}
    items = []
    for vendor in info.get("vendors") or []:
        for entry in vendor.get("sorted") or []:
            it = entry.get("item") or {}
            if not it:
                continue
            items.append({"sku_id": it.get("Id"), "name": it.get("Name"),
                          "num": it.get("Num"), "price": it.get("Price"),
                          "shop": vendor.get("shopName")})
    return {"count": info.get("cartNum"), "checked": info.get("checkedWareNum"),
            "total_price": info.get("Price"), "items": items}


def list_coupons(raw: bool = False):
    """我的优惠券（quan.jd.com 服务端渲染页解析，2026-12-21 实测）。"""
    auth = load_auth()
    page = _get_html("https://quan.jd.com/user_quan.action", auth["cookie"])
    if raw:
        return {"html": page}
    coupons = []
    for block in re.split(r'class="coupon-item[\s"]', page)[1:]:
        price = re.search(r'class="c-price"[^>]*>(.*?)</div>', block, re.S)
        limit = re.search(r'class="c-limit"[^>]*>(.*?)</div>', block, re.S)
        time_ = re.search(r'class="c-time"[^>]*>(.*?)</div>', block, re.S)
        rng = re.search(r'限品类：</span>\s*<span[^>]*>(.*?)</span>', block, re.S)
        coupons.append({
            "value": _text(price.group(1)) if price else None,
            "limit": _text(limit.group(1)) if limit else None,
            "valid": _text(time_.group(1)) if time_ else None,
            "range": _text(rng.group(1)) if rng else None,
        })
    return {"count": len(coupons), "coupons": coupons}


def list_favorites(page: int = 1, raw: bool = False):
    """关注的商品（t.jd.com/follow/product 服务端渲染，2026-12-21 实测账号为空）。"""
    auth = load_auth()
    url = f"https://t.jd.com/follow/product?page={page}"
    html = _get_html(url, auth["cookie"])
    if raw:
        return {"html": html}
    empty = "您还没有关注过任何商品" in html
    items = []
    for m in re.finditer(r'item\.jd\.com/(\d+)\.html"[^>]*>(.*?)</a>', html, re.S):
        name = _text(m.group(2))
        if name:
            items.append({"sku_id": m.group(1), "name": name})
    seen, uniq = set(), []
    for it in items:
        if it["sku_id"] not in seen:
            seen.add(it["sku_id"]); uniq.append(it)
    return {"page": page, "empty": empty, "count": len(uniq), "items": uniq,
            "note": "有收藏时的条目结构未实测（实测账号收藏为空），解析对不上时用 raw 核对。"}


def list_addresses(raw: bool = False):
    """收货地址列表只读（easybuy.jd.com 服务端渲染，2026-12-21 实测）。含隐私，仅返回给账号本人。"""
    auth = load_auth()
    html = _get_html("https://easybuy.jd.com/address/getEasyBuyList.action",
                     auth["cookie"], referer="https://t.jd.com/follow/product")
    if raw:
        return {"html": html}
    pairs = re.findall(r'class="label"[^>]*>([^<]+)</span>\s*<div class="fl"[^>]*>(.*?)</div>',
                       html, re.S)
    addresses, current = [], {}
    for label, value in pairs:
        label = label.strip().rstrip("：:")
        if label == "收货人" and current:
            addresses.append(current); current = {}
        current[label] = _text(value)
    if current:
        addresses.append(current)
    return {"count": len(addresses), "addresses": addresses}
