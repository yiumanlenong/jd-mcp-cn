"""导入京东 cookie。从 stdin 或文件读取，支持 cookie 字符串、
浏览器插件导出的 JSON 数组、或 {"cookie": "..."} 对象。
写入 ~/.jd-cn/auth.json（0600），不回显 cookie 值。"""

import sys

from .client import auth_path, cookie_names, parse_cookie_input, save_auth


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        try:
            text = open(argv[0], encoding="utf-8").read()
        except OSError as e:
            sys.exit(f"读取文件失败：{e}")
    else:
        text = sys.stdin.read()
    if not text.strip():
        sys.exit("没有读到内容。请把导出的 cookie 通过文件或 stdin 传入。")
    try:
        cookie = parse_cookie_input(text)
    except Exception as e:
        sys.exit(f"解析 cookie 失败：{e}")
    names = cookie_names(cookie)
    if "thor" not in names and "pt_key" not in names:
        print("警告：缺少 thor/pt_key，登录态大概率不可用。", file=sys.stderr)
    save_auth({"cookie": cookie})
    print(f"已写入 {auth_path()}（权限 0600），共 {len(names)} 个 cookie，"
          f"thor {'有' if 'thor' in names else '无'}。")


if __name__ == "__main__":
    main()
