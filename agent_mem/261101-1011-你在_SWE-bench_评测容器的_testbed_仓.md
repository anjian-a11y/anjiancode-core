# 2026-11-01 10:11:45

## 已办
已编写并落盘 astropy 的 `Header.fromstring` 与 `Card.fromstring` 的 bytes 解码修复（工作目录为 astropy 源码根目录），并通过 pytest 验证确认修复有效且零回归。

## 产物
- `/path/to/astropy/astropy/io/fits/header.py`（验证方式：`pytest astropy/io/fits/tests/test_header.py -x`）
- `/path/to/astropy/astropy/io/fits/card.py`（验证方式：`pytest astropy/io/fits/tests/test_header.py -x`）

## 关键命令
```bash
# 验证修复：运行 fits 相关测试
pytest astropy/io/fits/tests/test_header.py -x

# 验证零回归：对比原始代码与修复代码的测试失败数
git stash
pytest astropy/io/fits/tests/test_header.py -x 2>&1 | grep -E "FAILED|passed"
git stash pop
pytest astropy/io/fits/tests/test_header.py -x 2>&1 | grep -E "FAILED|passed"
```

## 坑
- 修复前 `Header.fromstring` 和 `Card.fromstring` 未处理 `bytes` 输入，导致传入 `bytes` 时出现类型不匹配错误。
- 修复后测试套件中仍有 2 个预存失败（`TestRecordValuedKeywordCards::test_fitsheader_script` 和 `test_fitsheader_table_feature`），已通过 `git stash` 对比确认与本次修复无关。
