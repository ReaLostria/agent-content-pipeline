<#
.SYNOPSIS
    把屏幕上任何有命令行入口的 Agent 变成流水线的 stage 执行器。

.DESCRIPTION
    契约：本脚本接收 <stage> <in.json> <out.json>，读输入、拼 prompt、
    调用底层 Agent 的命令行、从 stdout 里抓出第一个完整 JSON 对象，写回 out.json。

    模型常见的"不听话"都能吃：包 ```json 代码块、前面加一句"好的"、后面加解释。

.PARAMETER Agent
    预置档：dsh | gemini | custom

.PARAMETER Command
    -Agent custom 时必填。用 {prompt_file} 占位 prompt 文件路径。
    例：'python D:\agents\mine.py --prompt {prompt_file}'

.PARAMETER Model
    可选，透传给底层命令（dsh / gemini 都支持 --model）。

.PARAMETER TimeoutSeconds
    单次调用上限，默认 600。

.EXAMPLE
    # 由 run_content_pipeline.ps1 调用：
    # -ExternalAgent "powershell -File ..\adapters\cli-agent.ps1 -Agent dsh"
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)][string]$Stage,
    [Parameter(Mandatory = $true, Position = 1)][string]$InFile,
    [Parameter(Mandatory = $true, Position = 2)][string]$OutFile,

    [ValidateSet('dsh', 'gemini', 'custom')][string]$Agent = 'dsh',
    [string]$Command = '',
    [string]$Model = '',
    [int]$TimeoutSeconds = 600,
    [string]$AgentsDir = ''
)

$ErrorActionPreference = 'Stop'
$stage = $Stage.ToLower()

# ---------------------------------------------------------------- 定位规格文件
if ([string]::IsNullOrWhiteSpace($AgentsDir)) {
    $here = Split-Path -Parent $MyInvocation.MyCommand.Path
    $AgentsDir = Join-Path (Split-Path -Parent $here) 'agents'
}
$specName = switch ($stage) {
    'bot1' { 'bot1_researcher.md' }
    'bot2' { 'bot2_writer.md' }
    'bot4' { 'bot4_producer.md' }
    default { throw ("cli-agent 不接受 stage=" + $Stage + "（bot3 必须留在本地做确定性核验）") }
}
$specPath = Join-Path $AgentsDir $specName
if (-not (Test-Path -LiteralPath $specPath)) { throw ("找不到 stage 规格：" + $specPath) }

$spec = Get-Content -LiteralPath $specPath -Raw -Encoding UTF8
$payload = Get-Content -LiteralPath $InFile -Raw -Encoding UTF8

# ---------------------------------------------------------------- 拼 prompt
$prompt = @"
你是这条内容流水线里的「$stage」阶段。严格按下面的规格工作。

===== 你的规格（唯一权威） =====
$spec

===== 本轮的输入（JSON） =====
$payload

===== 输出要求 =====
1. 只输出一个 JSON 对象，不要 Markdown 代码块，不要解释，不要前后缀。
2. 顶层字段必须与规格里"输出"一节一致。
3. 所有数字必须来自输入里给出的事实；找不到就省略，不要编。
"@

$tmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("acp_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null
$promptFile = Join-Path $tmpDir 'prompt.txt'
[System.IO.File]::WriteAllText($promptFile, $prompt, (New-Object System.Text.UTF8Encoding($false)))

# ---- trace：把"这一轮发生了什么"落成 jsonl（不是伪造的思维链） ----
$script:tracePath = Join-Path (Split-Path -Parent $OutFile) ("trace" + [IO.Path]::DirectorySeparatorChar + $Stage + ".jsonl")
$script:traceDir = Split-Path -Parent $script:tracePath
if (-not (Test-Path $script:traceDir)) { New-Item -ItemType Directory -Force -Path $script:traceDir | Out-Null }
if (Test-Path $script:tracePath) { Remove-Item $script:tracePath -Force }
function Write-Trace([string]$Kind, [hashtable]$Fields) {
    $rec = [ordered]@{ t = (Get-Date).ToString("HH:mm:ss.fff"); kind = $Kind; stage = $Stage }
    foreach ($k in $Fields.Keys) { $rec[$k] = $Fields[$k] }
    $line = ($rec | ConvertTo-Json -Compress -Depth 5)
    [System.IO.File]::AppendAllText($script:tracePath, $line + "`n", (New-Object System.Text.UTF8Encoding($false)))
}

Write-Trace "prompt" @{ chars = $prompt.Length; agent = $Agent; model = $(if ($Model) { $Model } else { "default" }); file = (Split-Path -Leaf $promptFile) }

# ---------------------------------------------------------------- 组命令
$exe = ''
$argList = @()
switch ($Agent) {
    'dsh' {
        $exe = 'dsh'
        $argList = @('headless')
        if ($Model -ne '') { $argList += @('--model', $Model) }
        $argList += $prompt
    }
    'gemini' {
        $exe = 'gemini'
        $argList = @('-p')
        if ($Model -ne '') { $argList += @('-m', $Model) }
        $argList += $prompt
    }
    'custom' {
        if ([string]::IsNullOrWhiteSpace($Command)) { throw '-Agent custom 需要 -Command' }
        # 用 cmd /c 以便 Windows 下解析带空格的命令
        $exe = 'cmd'
        $expanded = $Command.Replace('{prompt_file}', $promptFile)
        $argList = @('/c', $expanded)
    }
}

Write-Host ("[cli-agent] stage=" + $stage + " agent=" + $Agent)

# ---------------------------------------------------------------- 调用
$stdout = ''
$stderr = ''
$exit = 0
if ($Agent -eq 'custom') {
    $out = & $exe @argList 2>&1
    $exit = $LASTEXITCODE
    $stdout = ($out | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] }) -join "`n"
    $stderr = ($out | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] }) -join "`n"
} elseif ($Agent -eq 'dsh') {
    # dsh 可能不在 PATH 上（桌面版自带），这里兜一下
    $candidates = @(
        'dsh',
        'D:\AI\DeepSeek\resources\runtime\cli\bin\dsh.cmd'
    )
    $resolved = $null
    foreach ($c in $candidates) {
        if (Get-Command $c -ErrorAction SilentlyContinue) { $resolved = $c; break }
        if (Test-Path -LiteralPath $c) { $resolved = $c; break }
    }
    if (-not $resolved) { throw 'dsh 不在 PATH 上，也没在默认安装位置找到；请用 -Agent custom 指定命令' }
    $out = & $resolved @argList 2>&1
    $exit = $LASTEXITCODE
    $stdout = ($out | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] }) -join "`n"
    $stderr = ($out | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] }) -join "`n"
} else {
    $out = & $exe @argList 2>&1
    $exit = $LASTEXITCODE
    $stdout = ($out | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] }) -join "`n"
    $stderr = ($out | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] }) -join "`n"
}

Remove-Item -Recurse -Force $tmpDir -ErrorAction SilentlyContinue

if ($exit -ne 0) {
    throw ("agent 退出码 " + $exit + "；stderr 尾部：" + $stderr.Substring([Math]::Max(0, $stderr.Length - 500)))
}

# ---------------------------------------------------------------- 抓 JSON
# 先剥 ```json 围栏，再从每个 '{' 起尝试解析，取第一个"能完整解析"的对象。
$text = $stdout -replace '(?s)```[a-zA-Z]*\s*', '' -replace '(?s)```', ''

function ConvertFrom-LooseJson {
    param([string]$Text)
    $idx = 0
    while ($true) {
        $start = $Text.IndexOf('{', $idx)
        if ($start -lt 0) { return $null }
        # 从 start 开始做括号配平（跳过字符串内的括号）
        $depth = 0; $inStr = $false; $esc = $false
        for ($i = $start; $i -lt $Text.Length; $i++) {
            $ch = $Text[$i]
            if ($inStr) {
                if ($esc) { $esc = $false }
                elseif ($ch -eq '\') { $esc = $true }
                elseif ($ch -eq '"') { $inStr = $false }
                continue
            }
            if ($ch -eq '"') { $inStr = $true; continue }
            if ($ch -eq '{') { $depth++ }
            elseif ($ch -eq '}') {
                $depth--
                if ($depth -eq 0) {
                    $candidate = $Text.Substring($start, $i - $start + 1)
                    try { return ($candidate | ConvertFrom-Json) } catch { break }
                }
            }
        }
        $idx = $start + 1
    }
}

$obj = ConvertFrom-LooseJson -Text $text
if ($null -eq $obj) {
    $head = $text.Substring(0, [Math]::Min(400, $text.Length))
    throw ("agent 的输出里找不到可解析的 JSON。输出开头：" + $head)
}

# ---------------------------------------------------------------- 写回
$json = $obj | ConvertTo-Json -Depth 20
[System.IO.File]::WriteAllText($OutFile, $json, (New-Object System.Text.UTF8Encoding($false)))
Write-Host ("[cli-agent] wrote " + $OutFile + " (" + $json.Length + " chars)")
Write-Trace "result" @{ exit = $exit; chars = $json.Length; out = (Split-Path -Leaf $OutFile) }
