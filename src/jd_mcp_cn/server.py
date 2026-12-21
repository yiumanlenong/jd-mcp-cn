"""京东消费者订单 MCP server（stdio，只读）。

工具：list_orders / get_order_detail / auth_status。
凭证来自用户在自己浏览器导出的 .jd.com cookie，
存 ~/.jd-cn/auth.json（0600），JD_AUTH_FILE 可覆盖。
"""

try:
    from mcp.server.fastmcp import FastMCP as _Server
except ImportError:
    from mcp.server.mcpserver import MCPServer as _Server

from . import client

mcp = _Server("jd-mcp-cn")


@mcp.tool()
def list_orders(page: int = 1, time_range: str = "recent_3m",
                status: str = "all", raw: bool = False) -> dict:
    """查询京东消费者订单列表（只读）。

    - page: 页码，从 1 开始，每页约 10 笔。
    - time_range: recent_3m=近三个月、this_year=今年内、last_year=去年；
      也可直接传网页版 d 参数值。
    - status: all=全部、wait_pay=待付款、wait_receive=待收货；
      也可直接传网页版 s 参数值（4096=全部）。
    - raw: True 返回原始 HTML（解析对不上时核对用）。
    摘要含订单号、时间、金额、状态、收货人、店铺、商品名。
    未导入 cookie 或已失效时返回 error 并说明导入方法。
    """
    try:
        return client.list_orders(page=page, time_range=time_range,
                                  status=status, raw=raw)
    except client.AuthError as e:
        return {"error": str(e)}


@mcp.tool()
def get_order_detail(order_id: str, raw: bool = False) -> dict:
    """查询京东订单详情（只读）。order_id 为订单号。"""
    try:
        return client.get_order_detail(order_id, raw=raw)
    except client.AuthError as e:
        return {"error": str(e)}


@mcp.tool()
def auth_status() -> dict:
    """查看京东 cookie 导入状态（不回显 cookie 值）。"""
    return client.auth_status()


def main():
    mcp.run()


if __name__ == "__main__":
    main()
