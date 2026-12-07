<#
.SYNOPSIS
    给"只有 GUI、没有命令行"的 Agent 用的半自动交接器。

.DESCRIPTION
    流程：
      1. 读 _agent_<stage>_in.json，连同 agents/<stage>.md 的规格，
         生成一份可直接粘贴的提示词 _agent_<stage>_prompt.md；
      2. 打印提示词前若干行 + 文件路径；
      3. 轮询等待你把 Agent 的输出保存成 _agent_<stage>_out.json；
      4. 校验 JSON 形状后放行。

    适用：Workbuddy / Antigravity / Gemini 网页 / 任何聊天窗口。零配置、零密钥。

.PARAMETER Stage
    bot1 | bot2 | bot4（bot3 必须留在本地）

.PARAMETER InFile
    run_content_pipeline.ps1 写出的 _agent_<stage>_in.json

.PARAMETER OutFile
    默认与 InFile 同目录的 _agent_<stage>_out.json

.PARAMETER WaitSeconds
    等多久，默认 600

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\adapters\handoff.ps1 -Stage bot2 `
      -InFile .\pipeline\runs\real_01\_agent_bot2_in.json
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)][string]$Stage,
    [Parameter(Mandatory = $true, Position = 1)][string]$InFile,
    [string]$OutFile = '',
    [int]$WaitSeconds = 600,
    [string]$AgentsDir = '',
    [switch]$PreviewOnly
)

$ErrorActionPreference = 'Stop'
$stage = $Stage.ToLower()

$InFile = (Resolve-Path -LiteralPath $InFile).Path
$dir = Split-Path -Parent $InFile
if ([string]::IsNullOrWhiteSpace($OutFile)) {
    $OutFile = Join-Path $dir ('_agent_' + $stage + '_out.json')
}

if ([string]::IsNullOrWhiteSpace($AgentsDir)) {
    $here = Split-Path -Parent $MyInvocation.MyCommand.Path
    $AgentsDir = Join-Path (Split-Path -Parent $here) 'agents'
}
$specName = switch ($stage) {
    'bot1' { 'bot1_researcher.md' }
    'bot2' { 'bot2_writer.md' }
    'bot4' { 'bot4_producer.md' }
    default { throw ("handoff 不接受 stage=" + $Stage + "（bot3 必须留在本地）") }
}
$specPath = Join-Path $AgentsDir $specName
if (-not (Test-Path -LiteralPath $specPath)) { throw ("找不到 stage 规格：" + $specPath) }

$spec = Get-Content -LiteralPath $specPath -Raw -Encoding UTF8
$payload = Get-Content -LiteralPath $InFile -Raw -Encoding UTF8

$prompt = @"
你是这条内容流水线里的「$stage」阶段。严格按下面的规格工作。

===== 你的规格（唯一权威） =====
$spec

===== 本轮的输入（JSON） =====
$payload

===== 输出要求 =====
1. 只输出一个 JSON 对象，不要 Markdown 代码块，不要解释。
2. 顶层字段必须与规格里"输出"一节一致。
3. 所有数字必须来自输入给出的事实；找不到就省略，不要编。
"@

$promptFile = Join-Path $dir ('_agent_' + $stage + '_prompt.md')
[System.IO.File]::WriteAllText($promptFile, $prompt, (New-Object System.Text.UTF8Encoding($false)))

Write-Host ""
Write-Host "==================== 人工交接 ===================="
Write-Host ("stage      : " + $stage)
Write-Host ("提示词文件 : " + $promptFile)
Write-Host ("输入文件   : " + $InFile)
Write-Host ("把结果存到 : " + $OutFile)
Write-Host "--------------------------------------------------"
Write-Host "步骤："
Write-Host "  1) 打开提示词文件，整段复制进你的 Agent 对话框"
Write-Host "  2) 复制它返回的 JSON"
Write-Host "  3) 粘贴保存到上面的『把结果存到』路径（UTF-8）"
Write-Host "=================================================="
Write-Host ""
Write-Host "---- 提示词前 28 行 ----"
($prompt -split "`n" | Select-Object -First 28) | ForEach-Object { Write-Host $_ }
Write-Host "---- 略（完整内容见文件） ----"
Write-Host ""

if ($PreviewOnly) {
    Write-Host "[handoff] -PreviewOnly：已生成提示词，未等待输出。"
    exit 0
}

if (Test-Path -LiteralPath $OutFile) {
    Remove-Item -LiteralPath $OutFile -Force
}

Write-Host ("[handoff] 等待文件出现（最多 " + $WaitSeconds + " 秒）...")
$deadline = (Get-Date).AddSeconds($WaitSeconds)
$found = $false
while ((Get-Date) -lt $deadline) {
    if (Test-Path -LiteralPath $OutFile) {
        Start-Sleep -Milliseconds 350   # 等编辑器写完
        $found = $true
        break
    }
    Start-Sleep -Milliseconds 500
}

if (-not $found) {
    throw ("[handoff] 超时：没有等到 " + $OutFile)
}

# 校验：能解析、顶层是对象、至少有一个字段
$raw = Get-Content -LiteralPath $OutFile -Raw -Encoding UTF8
$raw = $raw -replace '(?s)```[a-zA-Z]*\s*', '' -replace '(?s)```', ''
$obj = $null
try { $obj = $raw | ConvertFrom-Json } catch { throw ("[handoff] 输出不是合法 JSON：" + $_.Exception.Message) }
if ($null -eq $obj) { throw '[handoff] 输出是空的' }

$props = @($obj.PSObject.Properties).Count
if ($props -eq 0) { throw '[handoff] JSON 里没有任何字段' }

Write-Host ("[handoff] OK：解析到 " + $props + " 个顶层字段")
