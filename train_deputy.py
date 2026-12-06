#!/usr/bin/env python3
"""微调副官训练脚手架（计划第五节第 7 件，0926）：判官岗 QLoRA DPO（unsloth，venv 外建）。

8G 卡贴边方案（计划 3A 节钉参）：Qwen2.5-7B-Instruct 4bit + LoRA r16 α32。
本脚本跑在 unsloth 独立环境（不是本仓 venv），安装（一次性）：
  python3 -m venv ~/lrn/ai_venv_unsloth
  ~/lrn/ai_venv_unsloth/bin/pip install "unsloth@2024.8" datasets
用法:
  ./train_deputy.py --check              # 干跑：校验数据/配置，不加载模型
  ~/lrn/ai_venv_unsloth/bin/python train_deputy.py run/dpo_judge.jsonl   # 真跑（需 GPU 闲）
产出: run/deputy_judge_lora/（适配器，llama.cpp 转 GGUF 后可挂 llama-server 副官口）
"""
import argparse
import json
import os
import sys

CFG = dict(model="Qwen/Qwen2.5-7B-Instruct", load_4bit=True, lora_r=16, lora_alpha=32,
           lora_dropout=0.0, epochs=1, bs=1, grad_accum=8, lr=2e-4, max_len=4096, warmup=10)


def check(data_f):
    rows = [json.loads(l) for l in open(data_f) if l.strip()]
    for k in ("prompt", "chosen", "rejected"):
        miss = sum(1 for r in rows if not r.get(k))
        assert miss == 0, f"{k} 缺失 {miss} 行"
    n_ch = sum(1 for r in rows if r.get("label") == "换向")
    print(f"[check] {len(rows)} 对（换向 {n_ch} / 继续 {len(rows)-n_ch}），类平衡 {'OK' if 0.2 < n_ch/max(len(rows),1) < 0.8 else '偏斜，建议补弱类再训'}")
    print(f"[check] 配置: {json.dumps(CFG, ensure_ascii=False)}")
    print(f"[check] 样本量 {'< 5k 起训线，先攒数据（计划定档 5k 起训）' if len(rows) < 5000 else '达起训线'}")
    return rows


def train(rows):
    from unsloth import FastLanguageModel  # 延迟导入——--check 不依赖 unsloth 环境
    m, tok = FastLanguageModel.from_pretrained(CFG["model"], load_in_4bit=CFG["load_4bit"],
                                               max_seq_length=CFG["max_len"])
    m = FastLanguageModel.get_peft_model(m, r=CFG["lora_r"], lora_alpha=CFG["lora_alpha"],
                                         lora_dropout=CFG["lora_dropout"],
                                         target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                                                         "gate_proj", "up_proj", "down_proj"])
    from datasets import Dataset
    from trl import DPOConfig, DPOTrainer
    ds = Dataset.from_list(rows)
    tr = DPOTrainer(model=m, args=DPOConfig(
        output_dir="run/deputy_judge_lora", num_train_epochs=CFG["epochs"],
        per_device_train_batch_size=CFG["bs"], gradient_accumulation_steps=CFG["grad_accum"],
        learning_rate=CFG["lr"], warmup_steps=CFG["warmup"], bf16=True,
        logging_steps=5, save_strategy="epoch", max_prompt_length=2048, max_length=CFG["max_len"]),
        train_dataset=ds, processing_class=tok)
    tr.train()
    m.save_pretrained("run/deputy_judge_lora")
    print("[train] 适配器已落 run/deputy_judge_lora/")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", nargs="?", default="run/dpo_judge.jsonl")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    rows = check(a.data)
    if a.check:
        print("[check] 干跑结束（未加载模型）")
        return
    if not os.path.exists(os.path.expanduser("~/lrn/ai_venv_unsloth")):
        sys.exit("[train] 缺 unsloth 环境：python3 -m venv ~/lrn/ai_venv_unsloth && "
                 "~/lrn/ai_venv_unsloth/bin/pip install 'unsloth@2024.8' datasets")
    train(rows)


if __name__ == "__main__":
    main()
