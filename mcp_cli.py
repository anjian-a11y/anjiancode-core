#!/usr/bin/env python3
"""MCP stdio 网关（1017）：MCP 服务器 ↔ bash 通道桥。
agent 用法：mcp_cli.py list | mcp_cli.py call <server> <tool> '<json>'
  配置：~/lrn/ai/mcp_servers.json  {"名": {"cmd": [...]}, ...}
协议：line-delimited JSON-RPC 2.0，单次调用冷启动服务器后退出。"""
import json, os, signal, subprocess, sys, select, atexit

CFG = os.path.expanduser("~/lrn/ai/mcp_servers.json")


def _kill_tree(p):
    try:
        os.killpg(os.getpgid(p.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def rpc(p, payload, tmo):
    p.stdin.write((json.dumps(payload) + "\n").encode())
    p.stdin.flush()
    deadline_end = _wait(p, tmo)
    import time
    while time.time() < deadline_end:
        if p.poll() is not None:
            sys.stderr.write(f"[mcp] server exited rc={p.returncode}\n")
            return None
        r, _, _ = select.select([p.stdout], [], [], 1.0)
        if not r:
            continue
        line = p.stdout.readline()
        if not line:
            continue
        msg = json.loads(line)
        if msg.get("id") == payload["id"]:
            return msg
    sys.stderr.write(f"[mcp] rpc timeout ({tmo}s)\n")
    return None


def _wait(p, tmo):
    import time
    return time.time() + tmo


def load_cfg():
    """主配置 + plugins/*/mcp.json 合并（1022 plugin loader，agentplugins spec：
    目录含 plugin.json 才算插件；同名 server 主配置赢，插件只补缺）。"""
    cfg = json.load(open(CFG))
    pd = os.path.join(os.path.dirname(CFG), "plugins")
    for n in sorted(os.listdir(pd)) if os.path.isdir(pd) else []:
        d = os.path.join(pd, n)
        f = os.path.join(d, "mcp.json")
        if not (os.path.isfile(os.path.join(d, "plugin.json")) and os.path.isfile(f)):
            continue
        try:
            sub = json.load(open(f))
        except (OSError, ValueError):
            continue
        for k, v in sub.items():
            cfg.setdefault(k, v)
    return cfg


def start(name):
    cfg = load_cfg()
    if name not in cfg:
        sys.exit(f"[mcp] 未知服务器 {name}，可用: {', '.join(cfg)}")
    entry = cfg[name]
    cmd = [os.path.expandvars(c) for c in entry["cmd"]]
    env = {**os.environ, **entry.get("env", {})}
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                         start_new_session=True)
    atexit.register(_kill_tree, p)  # JVM 系服务器 stdin EOF 不自退（1017 实测），退出必杀树
    init = rpc(p, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                   "params": {"protocolVersion": "2024-11-05",
                              "capabilities": {},
                              "clientInfo": {"name": "bonsai-agent", "version": "1"}}}, 120)
    if not init or "error" in init:
        sys.exit(f"[mcp] initialize 失败: {init and init.get('error')}")
    p.stdin.write((json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n").encode())
    p.stdin.flush()
    return p


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    mode = sys.argv[1]
    if mode == "list":
        name = sys.argv[2]
        p = start(name)
        r = rpc(p, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, 60)
        for t in (r or {}).get("result", {}).get("tools", []):
            desc = (t.get("description") or "").split("\n")[0][:90]
            print(f"{t['name']:34s} {desc}")
    elif mode == "call":
        name, tool = sys.argv[2], sys.argv[3]
        args = json.loads(sys.argv[4]) if len(sys.argv) > 4 else {}
        p = start(name)
        r = rpc(p, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": tool, "arguments": args}}, 300)
        if not r:
            sys.exit(1)
        if "error" in r:
            sys.exit(f"[mcp] error: {r['error']}")
        for c in r["result"].get("content", []):
            print(c.get("text", json.dumps(c, ensure_ascii=False)))
    else:
        sys.exit(f"[mcp] 未知模式 {mode}")


if __name__ == "__main__":
    main()
