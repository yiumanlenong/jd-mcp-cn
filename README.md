# jd-mcp-cn

京东消费者订单只读 MCP server（非官方）。查询自己账号的「我的订单」列表与详情，供 AI 助手查午餐外卖、普通商品等购买记录。

## 工具

| 工具 | 说明 |
|---|---|
| `list_orders(page, time_range, status, raw)` | 订单列表。time_range: recent_3m/this_year/last_year/年份数字；status: all/wait_pay/wait_receive/finished/cancelled |
| `get_order_detail(order_id, raw)` | 订单详情 |
| `list_cart(raw)` | 购物车查看（只读） |
| `list_coupons(raw)` | 我的优惠券 |
| `list_favorites(raw)` | 关注的商品 |
| `list_addresses(raw)` | 收货地址列表（只读） |
| `auth_status()` | cookie 导入状态（不回显值） |

## 原理

京东网页版订单页是前端应用，数据走 `api.m.jd.com/client.action` 网关，functionId=`pcorder_center_list`（列表）/ `pcorder_center_search`（按订单号搜索），appid=`order-jd-com`，body 为表单字段里的 JSON。2026-12-21 已用真实账号实测：近三个月共 51 笔，订单号/时间/金额/状态/店铺/商品与记录一致。登录 cookie 为 `.jd.com` 域完整 cookie（含 thor/flash/pt_st/pin/unick 等，新版登录无 pt_key/pt_pin），建议整份导出。

## 安装与导入登录态

```bash
pip install .
```

1. 在自己 Chrome 登录京东（jd.com），打开「我的订单」确认已登录。
2. 用 cookie 导出插件导出 `.jd.com` 域的完整 cookie（JSON 数组或 cookie 字符串均可）。
3. 导入：`jd-import-auth < cookie.json`，写入 `~/.jd-cn/auth.json`（0600，可用 `JD_AUTH_FILE` 覆盖路径）。

cookie 过期后重新导出导入即可。工具不实现扫码/密码登录，不绕过验证码。

## 只读边界

- 只发 GET 请求读订单列表/详情页；不下单、不支付、不取消、不改账号。
- 凭证只存本机文件，不写进代码或仓库。
- 请求保持低频，京东风控较严，不要批量翻页扫全量历史。

## 已知未知数

- d/s 档位已实测：往年 d 直接传年份数字；s 待付款=1、待收货=128、已完成=1024、已取消=-1、全部=4096。
- 商品搜索、商品详情价格、京豆、会员信息接口需要京东 PSign 签名（h5st + 设备指纹），无签名被拒绝，未实现。
- 收藏为空时已实测；有收藏时的条目解析结构未实测，可用 raw 核对。
- cookie 存活时长未实测；异地 IP 使用可能触发京东风控（验证码/限制），工具不代为绕过。假 cookie 实测返回明确报错并提示重新导出。

## 免责声明

非官方工具，仅供查询本人账号订单。使用风险自担，请遵守京东服务条款。
