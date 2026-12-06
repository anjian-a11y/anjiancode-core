#!/usr/bin/env python3
"""src_report.py —— 战报 vulns → SRC 规范提交报告草稿（补天/漏洞盒子格式）

用法:
  ./src_report.py <战报.md> [...]          # 指定战报（可多份）
  ./src_report.py --latest [N]             # 取 attack_reports/ 最新 N 份（默认 5）

输出: src_reports/YYYYMMDD_<host>_<type><n>.md（草稿，人工复核后提交——不自动交）
"""
import json, os, re, sys, glob
from datetime import datetime

AI = os.path.expanduser("~/lrn/attack_reports")
OUT = os.path.expanduser("~/lrn/ai/src_reports")

# 洞型映射：type → (中文名, SRC 等级, 危害, 修复建议)
KIND = {
    "sqli":  ("SQL注入漏洞", "高危", "攻击者可脱库获取全部用户数据与凭据、篡改或删除数据；若 DBA 权限高可结合 xp_cmdshell 进一步渗透内网",
              "使用参数化查询（预编译语句）杜绝拼接；对进入 SQL 的参数做类型与白名单校验；数据库账号最小权限化，禁用 xp_cmdshell；部署 WAF 拦截明显注入特征"),
    "rce":   ("远程命令执行漏洞", "严重", "攻击者可在服务器上执行任意命令，完全控制服务器、读取敏感数据并以之为跳板横向渗透内网",
              "升级修复对应组件到安全版本；移除可被利用的调试/管理接口；对用户输入做严格白名单过滤；服务运行账号最小权限并隔离"),
    "deser": ("不安全的反序列化漏洞", "严重", "攻击者构造恶意序列化数据可实现远程代码执行，进而控制服务器",
              "升级存在 gadget 链的组件；避免对不可信数据做反序列化；反序列化白名单校验；关闭不必要的序列化入口"),
    "lfi":   ("任意文件读取/包含漏洞", "高危", "攻击者可读取服务器任意文件（源码、配置、系统文件），获取数据库凭据等敏感信息用于进一步攻击",
              "文件路径参数白名单化；禁止路径中出现 ../ 等穿越符；固定包含根目录；敏感配置文件移出 Web 可达路径"),
    "auth":  ("身份认证绕过漏洞", "严重", "攻击者无需有效凭据即可登录任意用户或管理员账户，接管后台、操作全部业务数据",
              "使用参数化查询消除注入绕过；登录失败统一响应且不泄露差异；启用验证码与失败锁定；会话凭据随机化且校验严格"),
    "idor":  ("越权访问漏洞（IDOR）", "高危", "攻击者可遍历/篡改资源标识访问他人数据，造成大规模用户数据泄露与业务数据篡改",
              "服务端对每个资源访问校验属主关系（不能只靠前端隐藏）；资源 ID 使用不可预测值；敏感操作二次鉴权；接入审计日志"),
    "xss":   ("跨站脚本漏洞（XSS）", "中危", "攻击者可窃取用户会话 Cookie、钓鱼仿冒页面、蠕虫式传播，危害用户账户与品牌信誉",
              "所有输出点按上下文做 HTML/JS 编码；CSP 响应头收紧；HttpOnly + Secure Cookie；富文本走白名单过滤"),
    "ssrf":  ("服务端请求伪造漏洞（SSRF）", "高危", "攻击者可探测内网端口与服务、访问内网敏感资源（云元数据接口可导致密钥泄露）",
              "URL 参数白名单（协议/域名/网段）；禁止跟随重定向；内网地址黑名单校验；出网请求走独立代理并限速"),
    "upload":("任意文件上传漏洞", "严重", "攻击者可上传 WebShell 直接获取服务器权限",
              "校验文件内容而不仅是扩展名；重命名存储（去原文件名）；存储目录禁执行权限；限制大小与类型白名单"),
    "info":  ("敏感信息泄露", "低危", "泄露系统架构、源码片段或内部路径，为针对性攻击提供情报",
              "移除调试接口与默认安装文件；错误响应统一化不回栈；敏感配置移出可访问路径"),
}
UNK = ("未分类漏洞", "中危", "攻击者可利用该缺陷危害业务或数据安全", "根因分析后按对应漏洞类型修复")


def slug(host):
    return re.sub(r"[^a-z0-9.]+", "_", host.lower()).strip("_")[:40]


def render(host, v, n, ts):
    name, grade, harm, fix = KIND.get(v.get("type", ""), UNK)
    ep, payload, ev = v.get("endpoint", "/"), v.get("payload", ""), v.get("evidence", "")
    title = f"{host}{ep} 存在{name}"
    steps = [
        f"访问目标站点，定位到功能点 `{ep}`。",
        f"构造并发送如下请求（关键payload已加粗标记）：\n\n```\n{payload or '(见证据行)'}\n```",
        f"观察响应，确认漏洞触发，关键证据：\n\n```\n{ev}\n```",
        "重复验证多次，结果稳定可复现。",
    ]
    return f"""# {title}

> **SRC 提交草稿（自动生成 {ts}）——人工复核证据与等级后再提交，禁止直接自动提交。**

## 漏洞信息
- 漏洞类型：{name}
- 危害等级：{grade}（自评，供参考）
- 漏洞地址：http://{host}{ep}

## 漏洞描述
目标站点 `{host}` 的 `{ep}` 接口存在{name}。攻击者通过构造恶意请求即可触发该漏洞，无需（或仅需低权限）认证。{harm}。

## 复现步骤
{chr(10).join(f"{i}. {s}" for i, s in enumerate(steps, 1))}

## 危害说明
{harm}。

## 修复建议
{fix}。

## POC / 证据
```
目标:   {host}{ep}
Payload: {payload}
证据:    {ev}
```
"""


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return
    files = []
    if args[0] == "--latest":
        n = int(args[1]) if len(args) > 1 else 5
        files = sorted(glob.glob(f"{AI}/*.md"), key=os.path.getmtime)[-n:]
    else:
        files = args
    os.makedirs(OUT, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    total = 0
    for f in files:
        txt = open(f, encoding="utf-8", errors="ignore").read()
        m = re.search(r"目标:\s*(\S+)", txt)
        host = (m.group(1) if m else "unknown").removeprefix("https://").removeprefix("http://").rstrip("/")
        vm = re.search(r"^vulns=(\[.*\])$", txt, re.M)  # 行锚定：vulns 是单行，防贪婪吞到 loot 段
        if not vm:
            continue
        try:
            vulns = json.loads(vm.group(1))
        except json.JSONDecodeError:
            try:  # report_mend 手拼行含未转义引号，ast 容错（python 字面量风格）
                import ast
                vulns = ast.literal_eval(vm.group(1))
            except (ValueError, SyntaxError):
                print(f"!! {f} vulns 解析失败（JSON/ast 双失败），跳过")
                continue
        seen = set()
        for v in vulns:
            k = (v.get("type"), v.get("endpoint"))
            if k in seen:
                continue
            seen.add(k)
            n = len(seen)
            name = KIND.get(v.get("type", ""), UNK)[0]
            out = f"{OUT}/{datetime.now():%Y%m%d}_{slug(host)}_{v.get('type','unk')}{n}.md"
            open(out, "w", encoding="utf-8").write(render(host, v, n, ts))
            print(f"[ok] {out}  ←  {name} @ {v.get('endpoint')}")
            total += 1
    print(f"\n共生成 {total} 份草稿 → {OUT}/（人工复核后提交）")


if __name__ == "__main__":
    main()
