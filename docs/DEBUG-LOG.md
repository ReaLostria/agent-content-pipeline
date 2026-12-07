# 开发中真实踩的坑

记录实现过程中**确实撞到并修掉**的问题，按发现顺序。

## 1. Windows PowerShell 5.1 没有三元运算符

**症状**：脚本在 PS 7 里跑得好好的，放到 5.1 直接 `Unexpected token`。

**原因**：`$x = $a ? 1 : 2`、`??`、`-Parallel` 都是 PS 7+ 语法。

**修法**：所有条件表达式改 `if/else` 赋值；并发需求改成顺序执行（本来也不需要并发）。
写完后用解析器做静态校验，而不是靠"跑一下看看"：

```powershell
$errs = $null
[void][System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$null, [ref]$errs)
if ($errs.Count) { $errs | ForEach-Object { $_.Message } }
```

## 2. `MAX_COINS` 探针误命中 `MAX_COINS_PER_TRADE`

**症状**：明明文档里 `MAX_COINS = 1000000000`，抽出来的却是别的值。

**原因**：正则 `MAX_COINS\s*=` 会匹配到 `MAX_COINS_PER_TRADE = 50000` 的前缀。

**修法**：所有键名探针加右边界 `(?!\w)`：

```powershell
pattern = 'MAX_COINS(?!\w)\s*[=:]?\s*([\d][\d_,]*(?:\.\d+)?(?:[eE][+-]?\d+)?)'
```

**教训**：抽取类正则的危险不在于"匹配不到"，而在于"匹配到错的还看起来正常"。边界保护比模式本身更重要。

## 3. 数字形态太多：`1e9` / `1,000,000` / `1_000_000`

**症状**：`MAX_COINS = 1e9` 被解析成 `1`。

**修法**：先清洗（去 `,` `_` 空白），再按 `[double]` 解析，最后按 `kind` 转 int/float：

```powershell
$clean = ($raw -replace "[,_\s]", "")
$num   = [double]::Parse($clean, [Globalization.CultureInfo]::InvariantCulture)
```

**注意**：一定要用 `InvariantCulture`，否则在中文/德文环境下小数点解析会变。

## 4. 事实缺失时审校直接崩：`You cannot call a method on a null-valued expression`

**症状**：文档只放 1 份（大量事实抽不到）时，`[BOT3] start` 之后立刻抛异常。

**定位**：`$_.ScriptStackTrace` 指向

```powershell
$probe = $script:Probes[([int]($claim.fact_id.Substring(1)) - 1)]
```

上游没抽到事实时 `$claim.fact_id` 是 `$null`，`.Substring()` 直接炸。

**修法**：不信任上游字段，先做形状校验再取：

```powershell
$probe = $null
$fid = [string]$claim.fact_id
if ($fid -match '^F(\d+)$') {
    $idx = [int]$Matches[1] - 1
    if ($idx -ge 0 -and $idx -lt $script:Probes.Count) { $probe = $script:Probes[$idx] }
}
if ($null -eq $probe) { /* 记为 FACT_MISSING，continue */ }
```

**教训**：`[int]` 强转 + 数组下标是 PowerShell 里最隐蔽的崩溃源——`[int]$null` 得到 0，`$arr[-1]` 取到最后一个元素，两者都不报错。

## 5. 审校不通过时抛异常退出，CI 无法按退出码断言

**症状**：CI 里只能判断"失败"，分不清是"运行错误"还是"审校没过"。

**原因**：用 `throw` 表达业务结论，导致退出码统一变成 1，还带一堆堆栈噪音。

**修法**：业务结论用退出码表达（`exit 2` / `exit 3`），`throw` 只留给真正的运行错误。

```powershell
if (-not $approved) { exit 2 }   # 审校未通过，不产出发布包
exit 0                            # 通过
```

## 6. `.gitattributes` 带 UTF-8 BOM，git 每次都告警

**症状**：每次 `git add` 都刷

```
中文文件名不转义，保证网页端可读 is not a valid attribute name: .gitattributes:1
```

**原因**：文件存成了带 BOM 的 UTF-8，git 不剥 BOM，第一行注释被当成属性规则解析。

**修法**：所有文本文件统一 **UTF-8 无 BOM + LF** 写入：

```python
io.open(path, "w", encoding="utf-8", newline="\n")     # 不写 utf-8-sig
```

读的时候反而要宽容：`encoding="utf-8-sig"`（能吃掉别人留下的 BOM）。

## 7. 相对路径在 PowerShell 里的两个陷阱

**症状 A**：`[System.IO.File]::ReadAllBytes("README.md")` 报找不到文件，明明 `cd` 到了那个目录。

**原因**：.NET 的当前目录是**进程级**的，`Set-Location` 只改 PowerShell 的 Location，不改 `[Environment]::CurrentDirectory`。

**修法**：给 .NET API 一律传绝对路径。

**症状 B**：`-RepoRoot ".\cases\bidblox"` 在脚本内部 `Join-Path` 后仍能工作，但换成绝对路径后再 `Get-ChildItem` 行为不同。

**修法**：脚本入口处统一 `Resolve-Path` 成绝对路径，内部只用绝对路径。

## 8. 脚本本身是 UTF-8 无 BOM，PowerShell 5.1 按 ANSI 解析 → 中文全乱、引号失配

**症状**：本地 `pwsh 7` 解析 0 错误；推到 GitHub Actions（`shell: powershell` = 5.1）后 `Static parse check` 直接报 **56 条** parse error，且日志里的中文是这样的：

```
PARSE ERROR pipeline\run_content_pipeline.ps1: Unexpected token 'é•œå¤´æ‰«è¿‡ä»“åº“æ ¼å­å¢™"'
```

**原因**：`pwsh 7` 默认把无 BOM 的 `.ps1` 当 UTF-8；**Windows PowerShell 5.1 在中文系统上按 ANSI（CP950/CP936）读**。UTF-8 的多字节序列被拆成乱码字符，其中某些字节恰好是引号/括号，于是字符串提前闭合，后面全盘失配。

**修法**：给 `.ps1` 加 UTF-8 BOM（三字节 `EF BB BF`）。这是少数**必须加** BOM 的场合——加完后 5.1 和 7 都能正确读。

```python
data = open(p, "rb").read()
if not data.startswith(b"\xef\xbb\xbf"):
    open(p, "wb").write(b"\xef\xbb\xbf" + data)
```

**预防**：凡是要在 5.1 上跑的脚本、且含非 ASCII 字符，一律带 BOM；CI 里的 parse 检查就是为了在合并前抓住这个（本地用 7 测是测不出来的）。
