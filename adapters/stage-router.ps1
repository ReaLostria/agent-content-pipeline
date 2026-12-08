<#
.SYNOPSIS
    多 Agent 阶段路由器：按 _studio_plan.json 把每个阶段分发给各自指定的 AI 员工与模型。

.DESCRIPTION
    由 studio/server.py 或命令行传给 run_content_pipeline.ps1 的 -ExternalAgent：
      -ExternalAgent "powershell -NoProfile -ExecutionPolicy Bypass -File ..\adapters\stage-router.ps1 -PlanFile <plan.json>"
    不破坏原有单 Agent 接口，同时支持 bot1 / bot2 / bot4 各自绑定不同 Agent 与模型。
    bot3 永远不路由到外部（由主脚本锁定本地确定性核验）。
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$PlanFile,
    [Parameter(Mandatory = $true, Position = 0)][string]$Stage,
    [Parameter(Mandatory = $true, Position = 1)][string]$InFile,
    [Parameter(Mandatory = $true, Position = 2)][string]$OutFile
)

$ErrorActionPreference = 'Stop'
$stage = $Stage.ToLower()
if ($stage -eq 'bot3') {
    throw 'stage-router 拒绝路由 bot3：审校必须由本地确定性代码执行'
}

if (-not (Test-Path -LiteralPath $PlanFile)) {
    throw ('找不到路由计划文件：' + $PlanFile)
}

$plan = Get-Content -LiteralPath $PlanFile -Raw -Encoding UTF8 | ConvertFrom-Json
$cfg = $plan.stages.$stage
if ($null -eq $cfg) {
    throw ('路由计划未定义阶段：' + $stage)
}

$agent = [string]$cfg.agent
$model = ''
if ($null -ne $cfg.model) { $model = [string]$cfg.model }
$timeout = 600
if ($null -ne $cfg.timeout -and [int]$cfg.timeout -gt 0) { $timeout = [int]$cfg.timeout }

$here = Split-Path -Parent $MyInvocation.MyCommand.Path

if ($agent -eq 'replay') {
    $replayScript = Join-Path $here 'replay-agent.ps1'
    & powershell -NoProfile -ExecutionPolicy Bypass -File $replayScript $stage $InFile $OutFile
    exit $LASTEXITCODE
}

$runner = Join-Path $here 'agent_runner.py'
if (-not (Test-Path -LiteralPath $runner)) {
    throw ('找不到统一执行器：' + $runner)
}

$pyArgs = @($runner, '--stage', $stage, '--agent', $agent, '--in', $InFile, '--out', $OutFile, '--timeout', $timeout.ToString())
if (-not [string]::IsNullOrWhiteSpace($model)) {
    $pyArgs += @('--model', $model)
}
if ($null -ne $cfg.extra_prompt_file -and -not [string]::IsNullOrWhiteSpace([string]$cfg.extra_prompt_file)) {
    $pyArgs += @('--extra-prompt-file', [string]$cfg.extra_prompt_file)
}

$pyExe = 'python'
if ($null -ne $plan.python_exe -and -not [string]::IsNullOrWhiteSpace([string]$plan.python_exe)) {
    $pyExe = [string]$plan.python_exe
}
Write-Host ('[router] stage=' + $stage + ' -> agent=' + $agent + ' model=' + $(if ($model) { $model } else { 'default' }))
& $pyExe @pyArgs
exit $LASTEXITCODE
