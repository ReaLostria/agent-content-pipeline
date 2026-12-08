<#
.SYNOPSIS
    Bid Blox 内容生产流水线的定时 / 变更触发配置器。
.DESCRIPTION
    四种动作：
      Status    查看计划任务与 docs 目录的当前状态（默认动作，无副作用）
      Register  注册一个 Windows 计划任务：每天定点跑一次 run_content_pipeline.ps1
      Unregister 删除该计划任务
      Watch     前台监听 docs/*.md 变更，静止 N 秒后自动触发一次流水线（Ctrl+C 退出）
      RunOnce   立即手动跑一次（自动生成时间戳 RunId，方便与 demo_run 区分）
    兼容 Windows PowerShell 5.1。
.PARAMETER Action
    Status | Register | Unregister | Watch | RunOnce
.PARAMETER TaskName
    计划任务名，默认 BidBloxContentPipeline
.PARAMETER Time
    每日触发时刻，24 小时制 "HH:mm"，默认 03:30
.PARAMETER WatchDebounceSeconds
    Watch 模式的静止判定窗口（秒），默认 30
.PARAMETER NoFaults
    RunOnce 默认不注入故障；加此开关可注入（仅用于演示打回闭环）
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File content-tools\register_schedule.ps1 -Action Status
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File content-tools\register_schedule.ps1 -Action Register -Time 03:30
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File content-tools\register_schedule.ps1 -Action Watch -WatchDebounceSeconds 30
#>
[CmdletBinding()]
param(
    [ValidateSet("Status", "Register", "Unregister", "Watch", "RunOnce")]
    [string]$Action = "Status",

    [string]$TaskName = "BidBloxContentPipeline",

    [string]$Time = "03:30",

    [int]$WatchDebounceSeconds = 30,

    [string]$CaseRoot = "",

    [switch]$InjectFaults
)

$ErrorActionPreference = "Stop"

$ContentDir = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($CaseRoot)) {
    $CaseRoot = Join-Path (Split-Path -Parent $ContentDir) "cases\bidblox"
}
$RepoRoot   = (Resolve-Path -LiteralPath $CaseRoot).Path
$DocsDir    = Join-Path $RepoRoot "docs"
$Pipeline   = Join-Path $ContentDir "run_content_pipeline.ps1"
$LogPath    = Join-Path $ContentDir "schedule.log"

function Write-SchedLog {
    param([string]$Level, [string]$Message)
    $line = ((Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")) + " [$Level] " + $Message
    Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
    Write-Host $line
}

function Assert-Pipeline {
    if (-not (Test-Path -LiteralPath $Pipeline)) {
        throw ("找不到流水线脚本：" + $Pipeline)
    }
}

function Invoke-PipelineOnce {
    param([switch]$WithFaults)
    Assert-Pipeline
    $runId = "auto_" + (Get-Date).ToString("yyyyMMdd_HHmmss")
    $psArgs = @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-File", ('"' + $Pipeline + '"'),
        "-RunId", $runId,
        "-RepoRoot", ('"' + $RepoRoot + '"')
    )
    if ($WithFaults) { $psArgs += "-InjectFaults" }

    Write-SchedLog "RUN" ("start run_id=" + $runId)
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $proc = Start-Process -FilePath "powershell.exe" -ArgumentList $psArgs -Wait -PassThru -NoNewWindow
    $sw.Stop()
    Write-SchedLog "RUN" ("done run_id=" + $runId + " exit=" + $proc.ExitCode + " elapsed_ms=" + $sw.ElapsedMilliseconds)
    return $proc.ExitCode
}

switch ($Action) {

    "Status" {
        Write-Host "== 内容流水线定时配置状态 =="
        Write-Host ("content-tools : " + $ContentDir)
        Write-Host ("docs          : " + $DocsDir + "  (存在: " + (Test-Path -LiteralPath $DocsDir) + ")")
        Write-Host ("pipeline      : " + $Pipeline + "  (存在: " + (Test-Path -LiteralPath $Pipeline) + ")")

        $task = $null
        try { $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop } catch { $task = $null }
        if ($null -eq $task) {
            Write-Host ("计划任务      : 未注册（" + $TaskName + "）")
        } else {
            $info = Get-ScheduledTaskInfo -TaskName $TaskName
            Write-Host ("计划任务      : 已注册 " + $TaskName + "  State=" + $task.State)
            Write-Host ("上次运行      : " + $info.LastRunTime + "  结果=" + $info.LastTaskResult)
            Write-Host ("下次运行      : " + $info.NextRunTime)
            foreach ($tr in $task.Triggers) {
                Write-Host ("触发器        : " + $tr.CimClass.CimClassName + "  start=" + $tr.StartBoundary)
            }
            foreach ($ac in $task.Actions) {
                Write-Host ("动作          : " + $ac.Execute + " " + $ac.Arguments)
            }
        }

        if (Test-Path -LiteralPath $DocsDir) {
            $recent = Get-ChildItem -LiteralPath $DocsDir -Filter "*.md" -File |
                      Sort-Object LastWriteTime -Descending | Select-Object -First 3
            Write-Host "最近变更的 3 个文档："
            foreach ($f in $recent) {
                Write-Host ("  " + $f.LastWriteTime.ToString("yyyy-MM-dd HH:mm") + "  " + $f.Name)
            }
        }
        if (Test-Path -LiteralPath $LogPath) {
            Write-Host ("最近 5 条调度日志（" + $LogPath + "）：")
            Get-Content -LiteralPath $LogPath -Tail 5 -Encoding UTF8 | ForEach-Object { Write-Host ("  " + $_) }
        }
    }

    "Register" {
        Assert-Pipeline
        if ($Time -notmatch '^([01]\d|2[0-3]):([0-5]\d)$') {
            throw ("-Time 格式必须是 HH:mm（24 小时制），收到：" + $Time)
        }

        $argString = '-NoProfile -ExecutionPolicy Bypass -File "' + $Pipeline + '" -RunId auto_scheduled -RepoRoot "' + $RepoRoot + '"'
        $taskAction = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argString -WorkingDirectory $ContentDir
        $trigger    = New-ScheduledTaskTrigger -Daily -At $Time
        $settings   = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
        $principal  = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited

        $existing = $null
        try { $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop } catch { $existing = $null }
        if ($null -ne $existing) {
            Write-SchedLog "REGISTER" ("覆盖已存在的计划任务 " + $TaskName)
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        }

        Register-ScheduledTask -TaskName $TaskName `
            -Action $taskAction `
            -Trigger $trigger `
            -Settings $settings `
            -Principal $principal `
            -Description "Bid Blox 内容生产流水线：每天 $Time 从 docs/ 抽取事实生成社区图文与竖屏口播" | Out-Null

        Write-SchedLog "REGISTER" ("已注册 " + $TaskName + "  每日 " + $Time + "  工作目录 " + $ContentDir)
        Write-Host ""
        Write-Host "验证："
        Write-Host ("  powershell -ExecutionPolicy Bypass -File `"" + $PSCommandPath + "`" -Action Status")
        Write-Host ("  日志：" + $LogPath)
    }

    "Unregister" {
        $existing = $null
        try { $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop } catch { $existing = $null }
        if ($null -eq $existing) {
            Write-SchedLog "UNREGISTER" ("未找到计划任务 " + $TaskName + "，无需删除")
            break
        }
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-SchedLog "UNREGISTER" ("已删除计划任务 " + $TaskName)
    }

    "Watch" {
        Assert-Pipeline
        if (-not (Test-Path -LiteralPath $DocsDir)) { throw ("找不到 docs 目录：" + $DocsDir) }

        Write-SchedLog "WATCH" ("监听 " + $DocsDir + "  debounce=" + $WatchDebounceSeconds + "s  (Ctrl+C 退出)")

        $watcher = New-Object System.IO.FileSystemWatcher
        $watcher.Path = $DocsDir
        $watcher.Filter = "*.md"
        $watcher.IncludeSubdirectories = $false
        $watcher.NotifyFilter = [System.IO.NotifyFilters]::LastWrite -bor `
                                [System.IO.NotifyFilters]::FileName -bor `
                                [System.IO.NotifyFilters]::DirectoryName

        $pending    = $false
        $lastChange = Get-Date

        try {
            while ($true) {
                # 阻塞等待最多 1 秒；有事件则重置去抖计时
                $change = $watcher.WaitForChanged([System.IO.WatcherChangeTypes]::All, 1000)
                if (-not $change.TimedOut) {
                    $pending = $true
                    $lastChange = Get-Date
                    Write-SchedLog "WATCH" ("变更事件：" + $change.ChangeType + " " + $change.Name)
                }

                if ($pending) {
                    $idle = ((Get-Date) - $lastChange).TotalSeconds
                    if ($idle -ge $WatchDebounceSeconds) {
                        $pending = $false
                        Write-SchedLog "WATCH" ("docs 已静止 " + [int]$idle + "s，触发流水线")
                        try {
                            Invoke-PipelineOnce | Out-Null
                        } catch {
                            Write-SchedLog "ERROR" ("流水线异常：" + $_.Exception.Message)
                        }
                    }
                }
            }
        } finally {
            $watcher.Dispose()
            Write-SchedLog "WATCH" "监听已停止"
        }
    }

    "RunOnce" {
        $withFaults = $false
        if ($InjectFaults) { $withFaults = $true }
        $code = Invoke-PipelineOnce -WithFaults:$withFaults
        exit $code
    }
}
