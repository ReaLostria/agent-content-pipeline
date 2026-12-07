<#
.SYNOPSIS
    把本机有命令行入口的 Agent（dsh / gemini / codex / custom）接进流水线。

.DESCRIPTION
    契约：<stage> <in.json> <out.json>
    对 dsh / gemini / codex 直接委托给同目录的 agent_runner.py（UTF-8 stdin + 实时 JSONL trace）；
    对 custom 保持 PowerShell 自定义命令直调，兼容旧用法。
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)][string]$Stage,
    [Parameter(Mandatory = $true, Position = 1)][string]$InFile,
    [Parameter(Mandatory = $true, Position = 2)][string]$OutFile,

    [ValidateSet('dsh', 'gemini', 'codex', 'custom')][string]$Agent = 'dsh',
    [string]$Command = '',
    [string]$Model = '',
    [int]$TimeoutSeconds = 600,
    [string]$AgentsDir = ''
)

$ErrorActionPreference = 'Stop'
$stage = $Stage.ToLower()
if ($stage -eq 'bot3') {
    throw 'cli-agent 不接受 stage=bot3（bot3 必须留在本地做确定性核验）'
}

$here = Split-Path -Parent $MyInvocation.MyCommand.Path

if ($Agent -ne 'custom') {
    $runner = Join-Path $here 'agent_runner.py'
    $pyArgs = @($runner, '--stage', $stage, '--agent', $Agent, '--in', $InFile, '--out', $OutFile, '--timeout', $TimeoutSeconds.ToString())
    if (-not [string]::IsNullOrWhiteSpace($Model)) {
        $pyArgs += @('--model', $Model)
    }
    Write-Host ('[cli-agent] stage=' + $stage + ' agent=' + $Agent + ' model=' + $(if ($Model) { $Model } else { 'default' }))
    & python @pyArgs
    exit $LASTEXITCODE
}

if ([string]::IsNullOrWhiteSpace($Command)) { throw '-Agent custom 需要 -Command' }
if ([string]::IsNullOrWhiteSpace($AgentsDir)) {
    $AgentsDir = Join-Path (Split-Path -Parent $here) 'agents'
}
$specName = switch ($stage) {
    'bot1' { 'bot1_researcher.md' }
    'bot2' { 'bot2_writer.md' }
    'bot4' { 'bot4_producer.md' }
    default { throw ('cli-agent 不接受 stage=' + $Stage) }
}
$specPath = Join-Path $AgentsDir $specName
if (-not (Test-Path -LiteralPath $specPath)) { throw ('找不到 stage 规格：' + $specPath) }

$spec = Get-Content -LiteralPath $specPath -Raw -Encoding UTF8
$payload = Get-Content -LiteralPath $InFile -Raw -Encoding UTF8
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

$tmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ('acp_' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null
$promptFile = Join-Path $tmpDir 'prompt.txt'
[System.IO.File]::WriteAllText($promptFile, $prompt, (New-Object System.Text.UTF8Encoding($false)))

$traceDir = Join-Path (Split-Path -Parent $OutFile) 'trace'
if (-not (Test-Path -LiteralPath $traceDir)) { New-Item -ItemType Directory -Force -Path $traceDir | Out-Null }
$tracePath = Join-Path $traceDir ($stage + '.jsonl')

function Write-Trace {
    param([string]$Kind, [string]$Text, [string]$Source = 'adapter')
    $rec = [ordered]@{ t = (Get-Date).ToString('HH:mm:ss.fff'); stage = $stage; agent = 'custom'; source = $Source; kind = $Kind; text = $Text }
    [System.IO.File]::AppendAllText($tracePath, ($rec | ConvertTo-Json -Compress -Depth 5) + "`n", (New-Object System.Text.UTF8Encoding($false)))
}

Write-Trace -Kind 'read' -Text ('启动 custom 命令，prompt 长度 ' + $prompt.Length + ' 字符')
Write-Host ('[cli-agent] stage=' + $stage + ' agent=custom')

$expanded = $Command.Replace('{prompt_file}', $promptFile)
$out = & cmd /c $expanded 2>&1
$exit = $LASTEXITCODE
$stdout = ($out | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] }) -join "`n"
$stderr = ($out | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] }) -join "`n"
Remove-Item -Recurse -Force $tmpDir -ErrorAction SilentlyContinue

if ($exit -ne 0) {
    $tail = $stderr.Substring([Math]::Max(0, $stderr.Length - 500))
    Write-Trace -Kind 'error' -Text ('退出码 ' + $exit + '：' + $tail)
    throw ('agent 退出码 ' + $exit + '；stderr 尾部：' + $tail)
}

$text = $stdout -replace '(?s)```[a-zA-Z]*\s*', '' -replace '(?s)```', ''
function ConvertFrom-LooseJson {
    param([string]$Text)
    $idx = 0
    while ($true) {
        $start = $Text.IndexOf('{', $idx)
        if ($start -lt 0) { return $null }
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
    Write-Trace -Kind 'error' -Text ('无法抽取 JSON：' + $head)
    throw ('agent 的输出里找不到可解析的 JSON。输出开头：' + $head)
}

$json = $obj | ConvertTo-Json -Depth 20
[System.IO.File]::WriteAllText($OutFile, $json, (New-Object System.Text.UTF8Encoding($false)))
Write-Host ('[cli-agent] wrote ' + $OutFile + ' (' + $json.Length + ' chars)')
Write-Trace -Kind 'write' -Text ('写出 ' + (Split-Path -Leaf $OutFile) + '（' + $json.Length + ' 字符，exit=0）')
