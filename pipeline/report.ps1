# -*- coding: utf-8 -*-
<#
.SYNOPSIS
  复盘：把 pipeline/runs 下的每一轮跑成日报 / 周报，并生成平台反馈回流模板。

.DESCRIPTION
  这个脚本只做三件事，全部基于磁盘上已有的 run_manifest.json：
    1. 汇总（天数 × 通过率 × 平均尝试次数 × blocker 类型分布）
    2. 产出 Markdown 报告到 metrics/reports/
    3. 若无 feedback 文件则生成表头，供人工/脚本回填平台数据

  它不调用任何模型。数字全部来自跑批留下的 manifest —— 可复核。

.EXAMPLE
  .\report.ps1 -Period daily
  .\report.ps1 -Period weekly -OutFile metrics\reports\w49.md
#>
[CmdletBinding()]
param(
    [ValidateSet("daily", "weekly")][string]$Period = "daily",
    [int]$LookBackDays = 0,
    [string]$OutFile = "",
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
if (-not $here) { $here = Split-Path -Parent $MyInvocation.MyCommand.Path }
$repo = Split-Path -Parent $here
$runsDir = Join-Path $repo "pipeline\runs"
$metricsDir = Join-Path $repo "metrics"
$reportsDir = Join-Path $metricsDir "reports"
$feedbackPath = Join-Path $metricsDir "platform_feedback.csv"

New-Item -ItemType Directory -Force -Path $reportsDir | Out-Null

function Write-Line([string]$Text) { if (-not $Quiet) { Write-Host $Text } }

# ---------------------------------------------------------------- 读 manifest

if (-not (Test-Path $runsDir)) {
    Write-Line "没有找到 runs 目录：$runsDir"
    exit 1
}

$manifests = @()
foreach ($dir in Get-ChildItem $runsDir -Directory) {
    $mf = Join-Path $dir.FullName "run_manifest.json"
    if (-not (Test-Path $mf)) { continue }
    try { $m = Get-Content $mf -Raw -Encoding UTF8 | ConvertFrom-Json }
    catch { Write-Line "跳过损坏的 manifest：$mf"; continue }

    $when = $null
    foreach ($key in @("finished_at", "started_at", "generated_at")) {
        if ($when) { break }
        if ($m.$key) { try { $when = [datetimeoffset]::Parse($m.$key).LocalDateTime } catch { } }
    }
    if (-not $when) { $when = (Get-Item $mf).LastWriteTime }

    $blockers = @()
    $reviewPath = Join-Path $dir.FullName "03_review_v1.json"
    if (Test-Path $reviewPath) {
        try {
            $r1 = Get-Content $reviewPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($r1.issues) { $blockers = @($r1.issues | ForEach-Object { $_.code }) }
        } catch { }
    }

    $manifests += [pscustomobject]@{
        RunId    = $dir.Name
        When     = $when
        Day      = $when.ToString("yyyy-MM-dd")
        Week     = [int][Globalization.CultureInfo]::InvariantCulture.Calendar.GetWeekOfYear($when, [Globalization.CalendarWeekRule]::FirstFourDayWeek, [DayOfWeek]::Monday)
        Approved = [bool]$m.approved
        Attempts = if ($null -ne $m.attempts) { [int]$m.attempts } else { 0 }
        TotalMs  = if ($null -ne $m.elapsed_ms) { [int]$m.elapsed_ms } elseif ($null -ne $m.total_ms) { [int]$m.total_ms } else { 0 }
        Mode     = if ($m.mode) { [string]$m.mode } else { "" }
        Blockers = $blockers
    }
}

if (-not $manifests) {
    Write-Line "runs 目录里还没有可统计的 manifest（先跑一次 run_content_pipeline.ps1）。"
    exit 1
}

# ---------------------------------------------------------------- 过滤窗口

$now = Get-Date
if ($LookBackDays -gt 0) {
    $from = $now.Date.AddDays(-1 * $LookBackDays)
} elseif ($Period -eq "weekly") {
    $from = $now.Date.AddDays(-7)
} else {
    $from = $now.Date
}
$sel = @($manifests | Where-Object { $_.When -ge $from } | Sort-Object When)
if (-not $sel) {
    # 没有近期数据时退回全部，避免空报告
    $sel = @($manifests | Sort-Object When)
    Write-Line "注意：窗口内没有运行，报告回退为全部 $($sel.Count) 轮。"
}

# ---------------------------------------------------------------- 统计

$total = $sel.Count
$passed = @($sel | Where-Object Approved).Count
$firstPass = @($sel | Where-Object { $_.Attempts -le 1 -and $_.Approved }).Count
$rejected = @($sel | Where-Object { -not $_.Approved }).Count
$bounced = @($sel | Where-Object { $_.Attempts -gt 1 }).Count
$firstPassRate = if ($total -gt 0) { [math]::Round(100.0 * $firstPass / $total, 1) } else { 0 }
$finalRate = if ($total -gt 0) { [math]::Round(100.0 * $passed / $total, 1) } else { 0 }
$avgAttempts = if ($total -gt 0) { [math]::Round(($sel | Measure-Object Attempts -Average).Average, 2) } else { 0 }
$avgMs = if ($total -gt 0) { [int](($sel | Measure-Object TotalMs -Average).Average) } else { 0 }

$codeCount = @{}
foreach ($row in $sel) {
    foreach ($c in $row.Blockers) {
        if (-not $c) { continue }
        if ($codeCount.ContainsKey($c)) { $codeCount[$c] = $codeCount[$c] + 1 } else { $codeCount[$c] = 1 }
    }
}
$topCodes = @($codeCount.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 6)

# ---------------------------------------------------------------- 报告

$title = if ($Period -eq "weekly") { "内容流水线 · 周报" } else { "内容流水线 · 日报" }
$range = if ($LookBackDays -gt 0) { "最近 $LookBackDays 天" }
         elseif ($Period -eq "weekly") { "最近 7 天" } else { "今天（$($from.ToString('yyyy-MM-dd'))）" }

$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("# $title")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("- 区间：$range")
[void]$sb.AppendLine("- 生成时间：$($now.ToString('yyyy-MM-dd HH:mm:ss'))")
[void]$sb.AppendLine("- 样本：$total 轮（通过 $passed 轮）")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("## 关键指标")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("| 指标 | 值 |")
[void]$sb.AppendLine("|---|---|")
[void]$sb.AppendLine("| 一次通过率（首稿即可发） | $firstPassRate% |")
[void]$sb.AppendLine("| 最终通过率（打回后改对） | $finalRate% |")
[void]$sb.AppendLine("| 被退回改稿的轮数 | $bounced |")
[void]$sb.AppendLine("| 始终未通过 | $rejected |")
[void]$sb.AppendLine("| 平均尝试次数 | $avgAttempts |")
[void]$sb.AppendLine("| 平均耗时 | $avgMs ms |")
[void]$sb.AppendLine("")

if ($topCodes.Count -gt 0) {
    [void]$sb.AppendLine("## 首稿 blocker 分布（打回原因）")
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("| 代码 | 次数 |")
    [void]$sb.AppendLine("|---|---|")
    foreach ($kv in $topCodes) {
        [void]$sb.AppendLine("| ``$($kv.Key)`` | $($kv.Value) |")
    }
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("> 这些代码是**机械判定**的（数值对不上 / 事实无出处 / 泄漏内部标识符），不是模型自评。")
    [void]$sb.AppendLine("")
}

[void]$sb.AppendLine("## 逐轮明细")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("| 运行 | 时间 | 结果 | 尝试 | 耗时 | blocker |")
[void]$sb.AppendLine("|---|---|---|---|---|---|")
foreach ($row in $sel) {
    $res = if ($row.Approved) { "通过" } else { "打回" }
    $codes = if ($row.Blockers.Count -gt 0) { ($row.Blockers | Select-Object -Unique) -join ", " } else { "—" }
    [void]$sb.AppendLine("| ``$($row.RunId)`` | $($row.When.ToString('MM-dd HH:mm')) | $res | $($row.Attempts) | $($row.TotalMs) ms | $codes |")
}
[void]$sb.AppendLine("")

# ---------------------------------------------------------------- 平台反馈模板

if (-not (Test-Path $feedbackPath)) {
    $header = "date,run_id,platform,title,impressions,clicks,ctr,avg_watch_seconds,completion_rate,likes,comments,shares,saves,note"
    [System.IO.File]::WriteAllText($feedbackPath, $header + "`r`n", (New-Object System.Text.UTF8Encoding $false))
    Write-Line "已生成平台反馈模板：$feedbackPath"
}

$fbRows = @()
if (Test-Path $feedbackPath) {
    $fbRows = @(Import-Csv $feedbackPath -Encoding UTF8 | Where-Object { $_.date })
}
if ($fbRows.Count -gt 0) {
    [void]$sb.AppendLine("## 平台反馈（人工回填）")
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("| 平台 | 曝光 | 点击 | CTR | 均观看 | 完播 | 赞 | 藏 |")
    [void]$sb.AppendLine("|---|---|---|---|---|---|---|---|")
    foreach ($g in ($fbRows | Group-Object platform)) {
        $sum = $g.Group
        $imp = ($sum | Measure-Object { [double]$_.impressions } -Sum).Sum
        $clk = ($sum | Measure-Object { [double]$_.clicks } -Sum).Sum
        $ctr = if ($imp -gt 0) { "{0:P1}" -f ($clk / $imp) } else { "—" }
        $watch = ($sum | Measure-Object { [double]$_.avg_watch_seconds } -Average).Average
        $comp = ($sum | Measure-Object { [double]$_.completion_rate } -Average).Average
        $likes = ($sum | Measure-Object { [double]$_.likes } -Sum).Sum
        $saves = ($sum | Measure-Object { [double]$_.saves } -Sum).Sum
        [void]$sb.AppendLine(("| {0} | {1:N0} | {2:N0} | {3} | {4:N1}s | {5:P0} | {6:N0} | {7:N0} |" -f `
                    $g.Name, $imp, $clk, $ctr, $watch, $comp, $likes, $saves))
    }
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("> 回填方式：按 `platform_feedback.csv` 的表头逐行追加（每行一条内容 × 一个平台 × 一个观测日）。")
    [void]$sb.AppendLine("")
} else {
    [void]$sb.AppendLine("## 平台反馈（人工回填）")
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("还没有反馈数据。表头已生成在 ``metrics/platform_feedback.csv``，按行追加即可：")
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine('```')
    [void]$sb.AppendLine("date,run_id,platform,title,impressions,clicks,ctr,avg_watch_seconds,completion_rate,likes,comments,shares,saves,note")
    [void]$sb.AppendLine("2026-12-08,bidblox_demo_01,小红书,标题…,12500,940,0.0752,18.4,0.41,120,8,5,63,")
    [void]$sb.AppendLine('```')
    [void]$sb.AppendLine("")
}

# ---------------------------------------------------------------- 落盘

if (-not $OutFile) {
    $stamp = if ($Period -eq "weekly") { "weekly-$($now.ToString('yyyy-MM-dd'))" } else { "daily-$($now.ToString('yyyy-MM-dd'))" }
    $OutFile = Join-Path $reportsDir "$stamp.md"
}
[System.IO.File]::WriteAllText($OutFile, $sb.ToString(), (New-Object System.Text.UTF8Encoding $false))

Write-Line "报告已写入：$OutFile"
Write-Line ("样本 {0} 轮 · 一次通过 {1}% · 最终通过 {2}% · 平均尝试 {3} · 平均耗时 {4} ms" -f $total, $firstPassRate, $finalRate, $avgAttempts, $avgMs)
