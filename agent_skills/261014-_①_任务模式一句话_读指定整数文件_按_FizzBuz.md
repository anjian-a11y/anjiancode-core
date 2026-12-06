# 2026-10-14 23:42:23

**① 任务模式一句话**：读指定整数文件，按 FizzBuzz 规则（15→FizzBuzz、3→Fizz、5→Buzz、其余原样）逐行生成输出，并验证输出行数与输入一致。

**② 方法要点**：
- 先 `wc -l` 确认输入行数，作为后续行数校验基准
- 用 `cat > file << 'EOF'` 一次性写入 Python 脚本，逻辑顺序：先判 15（FizzBuzz）→ 3（Fizz）→ 5（Buzz）→ 其余原样
- 运行脚本，用 `wc -l` 验证输出行数等于输入行数，用 `grep -c` 抽查 FizzBuzz/Fizz/Buzz 用例

**③ 关键命令**：
```bash
# 1. 确认输入行数
wc -l numbers.txt

# 2. 写入 fizz.py
cat > fizz.py << 'EOF'
import sys

def fizzbuzz(n):
    if n % 3 == 0 and n % 5 == 0:
        return "FizzBuzz"
    if n % 3 == 0:
        return "Fizz"
    if n % 5 == 0:
        return "Buzz"
    return str(n)

def main():
    with open(sys.argv[1] if len(sys.argv) > 1 else "numbers.txt") as f:
        for line in f:
            line = line.strip()
            if line:
                print(fizzbuzz(int(line)))

if __name__ == "__main__":
    main()
EOF

# 3. 运行并验证
python3 fizz.py | wc -l
python3 fizz.py | grep -c "FizzBuzz"
python3 fizz.py | sed -n '
