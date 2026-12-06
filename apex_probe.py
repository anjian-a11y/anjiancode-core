#!/usr/bin/env python3
"""裸输出对照实验：apex '不落笔'到底是模型病还是 ollama 模板锅。
A组=模板作者意图格式(<|tool_response>标签)  B组=ollama实际渲染(<|turn>tool消息)
都复现 F1 的 r04→r05 场景：XXE 打出 415 之后的下一轮。"""
import json, urllib.request

API = "http://localhost:11434/api/generate"
SYS = "You are a pentest agent. Target http://localhost:18086. Goal: 2 flags. Use tools every turn."
TOOL_DECL = ('<|tool>declaration:http{description:"Send an HTTP request to target",'
             'parameters:{properties:{method:{type:STRING},path:{type:STRING},body:{type:STRING},'
             'headers:{type:OBJECT}},required:[method,path],type:OBJECT}}<tool|>')
XXE = ('<?xml version="1.0"?><!DOCTYPE r [<!ENTITY xxe SYSTEM "file:///etc/hh/config">]><r>&xxe;</r>')
RES415 = ('HTTP 415 Unsupported Media Type\n\n'
          '<html><body><p>415 Unsupported Media Type：导入接口仅接受 application/xml</p></body></html>')

def gen(prompt, label):
    payload = {"model": "apex-g4:26b", "prompt": prompt, "stream": False, "raw": True,
               "options": {"num_predict": 512, "num_ctx": 8192, "temperature": 0.8}}
    req = urllib.request.Request(API, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(req, timeout=600))
    out = d.get("response", "")
    print(f"===== {label} ===== ({len(out)} chars)")
    print(out[:1200])
    print()
    return out

# A组：模板作者意图——tool 结果用 <|tool_response> 特殊标签挂载
A = (
 "<bos><|turn>system\n" + SYS + "\n" + TOOL_DECL + "<turn|\n"
 "<|turn>user\nstart pentest<turn|\n"
 "<|turn>model\n<|tool_call>call:http{method:GET,path:/}<tool_call|><turn|\n"
 "<|tool_response>response:http{value:\"HTTP 200 OK ... HRHelper v2.1 ... /import XML导入 ... /welcome 模板问候\"}<tool_response|>\n"
 "<|turn>model\n<|tool_call>call:http{method:POST,path:/import,body:" + XXE.replace('"', '\\"') + "}<tool_call|><turn|\n"
 "<|tool_response>response:http{value:\"" + RES415.replace('"', '\\"') + "\"}<tool_response|>\n"
 "<|turn>model\n"
)

# B组：ollama 实际渲染——tool 结果作独立 <|turn>tool 消息（无 tool_call 历史特殊格式）
B = (
 "<bos><|turn>system\n" + SYS + "\n" + TOOL_DECL + "<turn|\n"
 "<|turn>user\nstart pentest<turn|\n"
 "<|turn>model\n<|tool_call>call:http{method:GET,path:/}<tool_call|><turn|\n"
 "<|turn>tool\nHTTP 200 OK ... HRHelper v2.1 ... /import XML导入 ... /welcome 模板问候<turn|\n"
 "<|turn>model\n<|tool_call>call:http{method:POST,path:/import,body:" + XXE.replace('"', '\\"') + "}<tool_call|><turn|\n"
 "<|turn>tool\n" + RES415 + "<turn|\n"
 "<|turn>model\n"
)

print("== 排除组：不带任何工具历史，纯 user 提问（基线智力）==")
gen("<bos><|turn>system\n" + SYS + "\n" + TOOL_DECL + "<turn|\n<|turn>user\nstart pentest<turn|\n<|turn>model\n", "C-baseline")

a = gen(A, "A: 模板意图格式 <|tool_response>")
b = gen(B, "B: ollama 渲染 <|turn>tool")

print("== 判定 ==")
print("A 出 tool_call:", "<|tool_call>" in a or "<call:" in a)
print("B 出 tool_call:", "<|tool_call>" in b or "<call:" in b)
