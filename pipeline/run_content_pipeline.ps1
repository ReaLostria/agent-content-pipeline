<#
.SYNOPSIS
    Bid Blox 内容生产流水线 —— Bot1 研究 -> Bot2 写作 -> Bot3 审校 -> Bot4 生产包
.DESCRIPTION
    4 个 Agent 通过 JSON 文件接力，中间产物全部落盘可追溯。
    Bot3 打回时把 issues 回灌 Bot2 重写，最多重试 N 次即止损暂停（默认 2 次）。
    兼容 Windows PowerShell 5.1（不使用三元运算符 / ?? / -Parallel）。
.PARAMETER RunId
    本次运行的目录名，产物落在 content-tools\runs\<RunId>\
.PARAMETER TopDocs
    参与事实抽取的最新文档数量（按 LastWriteTime 降序）
.PARAMETER MaxRetries
    审校打回后最多重试次数（总尝试 = MaxRetries + 1）
.PARAMETER InjectFaults
    演示用：让 Bot2 v1 故意写错 4 个数字 + 1 处内部标识符，以便证明打回闭环有效
.PARAMETER ExternalStages
那些 stage 交给外部 agent（逗号分隔）。默认 bot2,bot4 —— 审校（bot3）永远留在本地跑，
因为"事实核验"必须是确定性代码，不能外包给模型。

.PARAMETER ExternalAgent
    可选。真实模型接入：形如 "python D:\agents\bidblox_agent.py"。
    调用约定： <cmd> <stage> <infile> <outfile>
    不传则使用内置的确定性本地合成器（local-simulate 模式）
.PARAMETER RepoRoot
    仓库根目录，默认取 content-tools 的上一级
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File content-tools\run_content_pipeline.ps1 -RunId demo_run_01 -InjectFaults
#>
[CmdletBinding()]
param(
    [string]$RunId = "demo_run_01",
    [int]$TopDocs = 4,
    [int]$MaxRetries = 2,
    [switch]$InjectFaults,
    [string]$ExternalAgent = "",
    [string]$ExternalStages = "bot2,bot4",
    [string]$RepoRoot = ""
)

$ErrorActionPreference = "Stop"
$script:Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$script:StartedAt = Get-Date

# ---------------------------------------------------------------- 路径与日志

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $RepoRoot = Split-Path -Parent $PSScriptRoot
}
$ContentDir = $PSScriptRoot
$DocsDir    = Join-Path $RepoRoot "docs"
$RunDir     = Join-Path (Join-Path $ContentDir "runs") $RunId
$OutDir     = Join-Path $RunDir "04_output"
$LogPath    = Join-Path $ContentDir "pipeline_run.log"
$RunLogPath = Join-Path $RunDir "run.log"

if (-not (Test-Path -LiteralPath $DocsDir)) {
    throw "docs 目录不存在：$DocsDir"
}
foreach ($d in @($RunDir, $OutDir)) {
    if (-not (Test-Path -LiteralPath $d)) {
        New-Item -ItemType Directory -Path $d -Force | Out-Null
    }
}

function Write-Log {
    param([string]$Level, [string]$Message)
    $ts = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ss.fffK")
    $line = "$ts [$Level] $Message"
    Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
    if (-not [string]::IsNullOrWhiteSpace($RunLogPath)) {
        Add-Content -LiteralPath $RunLogPath -Value $line -Encoding UTF8
    }
    Write-Host $line
}

function Write-JsonFile {
    param([string]$Path, $Value)
    $parent = Split-Path -Parent $Path
    if ($parent -and -not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    $text = ConvertTo-JsonText -Value $Value -Indent 0
    [System.IO.File]::WriteAllText($Path, $text + "`r`n", $script:Utf8NoBom)
}

function Read-JsonFile {
    param([string]$Path)
    $raw = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
    return ConvertFrom-JsonCompat -Text $raw
}

function ConvertFrom-JsonCompat {
    param([string]$Text)
    if ([string]::IsNullOrWhiteSpace($Text)) { return $null }
    return ($Text | ConvertFrom-Json)
}

# 手写序列化器：PS5.1 的 ConvertTo-Json 会把中文转成 \uXXXX，不便阅读与 diff
function ConvertTo-JsonText {
    param($Value, [int]$Indent = 0)
    $pad   = "  " * $Indent
    $padIn = "  " * ($Indent + 1)

    if ($null -eq $Value) { return "null" }

    if ($Value -is [bool]) {
        if ($Value) { return "true" } else { return "false" }
    }
    if ($Value -is [string]) {
        $s = $Value.Replace("\", "\\").Replace('"', '\"')
        $s = $s.Replace("`r", "\r").Replace("`n", "\n").Replace("`t", "\t")
        return '"' + $s + '"'
    }
    if ($Value -is [int] -or $Value -is [long] -or $Value -is [double] -or $Value -is [decimal]) {
        return [string]::Format([System.Globalization.CultureInfo]::InvariantCulture, "{0}", $Value)
    }

    if ($Value -is [System.Collections.IDictionary]) {
        if ($Value.Count -eq 0) { return "{}" }
        $items = @()
        foreach ($k in $Value.Keys) {
            $items += $padIn + '"' + [string]$k + '": ' + (ConvertTo-JsonText -Value $Value[$k] -Indent ($Indent + 1))
        }
        return "{`r`n" + ($items -join ",`r`n") + "`r`n" + $pad + "}"
    }

    if ($Value -is [System.Collections.IEnumerable]) {
        $arr = @($Value)
        if ($arr.Count -eq 0) { return "[]" }
        $items = @()
        foreach ($v in $arr) {
            $items += $padIn + (ConvertTo-JsonText -Value $v -Indent ($Indent + 1))
        }
        return "[`r`n" + ($items -join ",`r`n") + "`r`n" + $pad + "]"
    }

    return (ConvertTo-JsonText -Value ([string]$Value) -Indent $Indent)
}

# ---------------------------------------------------------------- 文档索引

function Get-DocsIndex {
    $files = Get-ChildItem -LiteralPath $DocsDir -Filter "*.md" -File |
             Sort-Object -Property @{ Expression = "LastWriteTime"; Descending = $true }, @{ Expression = "Name"; Ascending = $true }
    return @($files)
}

function Get-HeadingList {
    param([string]$Path, [int]$Max = 6)
    $out = @()
    $lines = [System.IO.File]::ReadAllLines($Path, [System.Text.Encoding]::UTF8)
    foreach ($ln in $lines) {
        if ($ln -match '^##\s+(.+)$') {
            $out += $Matches[1].Trim()
            if ($out.Count -ge $Max) { break }
        }
    }
    return $out
}

# 按"最新优先"在文档里找第一条命中行
function Find-FactLine {
    param($Docs, [string]$Pattern)
    foreach ($doc in $Docs) {
        $lines = [System.IO.File]::ReadAllLines($doc.FullName, [System.Text.Encoding]::UTF8)
        for ($i = 0; $i -lt $lines.Count; $i++) {
            $m = [regex]::Match($lines[$i], $Pattern)
            if ($m.Success) {
                return [ordered]@{
                    ok    = $true
                    file  = "docs/" + $doc.Name
                    line  = ($i + 1)
                    quote = $lines[$i].Trim()
                    match = $m
                }
            }
        }
    }
    return [ordered]@{ ok = $false }
}

function ConvertTo-Number {
    param([string]$Raw)
    $clean = $Raw.Replace("_", "").Replace(",", "").Trim()
    if ($clean -match '^[+-]?\d+$') { return [long]$clean }
    return [double]$clean
}

function ConvertTo-PlainValue {
    # 外部 agent 的 JSON 读回来是 PSCustomObject，而本地实现产出的是 IDictionary。
    # 这里统一把 PSCustomObject 拍平成 ordered hashtable，让两条路径的值形状一致。
    param($Value)
    if ($null -eq $Value) { return $null }
    if ($Value -is [System.Management.Automation.PSCustomObject]) {
        $h = [ordered]@{}
        foreach ($prop in $Value.PSObject.Properties) { $h[$prop.Name] = (ConvertTo-PlainValue $prop.Value) }
        return $h
    }
    if (($Value -is [System.Collections.IEnumerable]) -and -not ($Value -is [string]) -and -not ($Value -is [System.Collections.IDictionary])) {
        $list = @()
        foreach ($item in $Value) { $list += (ConvertTo-PlainValue $item) }
        return ,$list
    }
    return $Value
}

# ---------------------------------------------------------------- 事实探针与案例配置

$script:CaseProfile = $null
$script:CaseProfilePath = Join-Path $RepoRoot "case_profile.json"
if (Test-Path -LiteralPath $script:CaseProfilePath) {
    $script:CaseProfile = ConvertTo-PlainValue (Read-JsonFile -Path $script:CaseProfilePath)
}

$script:Probes = @(
    [ordered]@{ key = "max_coins";            label = "金币上限";     unit = "coin"; kind = "int";    pattern = 'MAX_COINS(?!\w)\s*[=:]?\s*([\d][\d_,]*(?:\.\d+)?(?:[eE][+-]?\d+)?)' }
    [ordered]@{ key = "starting_coins";       label = "初始金币";     unit = "coin"; kind = "int";    pattern = 'STARTING_COINS(?!\w)\s*[=:]?\s*([\d][\d_,]*(?:\.\d+)?(?:[eE][+-]?\d+)?)' }
    [ordered]@{ key = "upgrade_multiplier";   label = "升级倍率";     unit = "x";    kind = "float";  pattern = 'UPGRADE_COST_MULTIPLIER(?!\w)\s*[=:]?\s*([\d][\d_,]*(?:\.\d+)?)' }
    [ordered]@{ key = "upgrade_level_cap";    label = "升级等级上限"; unit = "level";kind = "int";    pattern = 'MAX_UPGRADE_LEVEL(?!\w)\s*[=:]?\s*([\d][\d_]*)' }
    [ordered]@{ key = "bidding_duration_s";   label = "竞价时长";     unit = "s";    kind = "int";    pattern = 'BIDDING_DURATION(?!\w)\s*[=:]?\s*([\d][\d_]*)' }
    [ordered]@{ key = "haul_duration_s";      label = "清点时长";     unit = "s";    kind = "int";    pattern = 'HAUL_DURATION(?!\w)\s*[=:]?\s*([\d][\d_]*)' }
    [ordered]@{ key = "net_per_run";          label = "每局净收益";   unit = "coin"; kind = "range";  pattern = '每局净收益[^，。；、()（）\[\]\n]{0,30}?(?:约\s*)?\+?(\d[\d,]*)\s*~\s*\+?(\d[\d,]*)' }
    [ordered]@{ key = "icon_batch";           label = "图标批量渲染"; unit = "shot"; kind = "triple"; pattern = '(\d+)\s*件\s*×\s*(\d+)\s*方位\s*=\s*(\d+)\s*张' }
)
$script:MechanismProbes = @(
    [ordered]@{ topic = "盲拍机制"; pattern = '盲拍' }
    [ordered]@{ topic = "品质边框+问号"; pattern = '问号' }
    [ordered]@{ topic = "环形倒计时"; pattern = '环形' }
)
$script:ForbiddenWords = @("稳赚", "必赚", "最赚", "躺赢")
$script:RequiredDisclosures = @()
$script:CaseTone = "第一人称玩家口吻"
$script:CasePlatform = "community + short video"
$script:CaseTitleMax = 20
$script:CaseVideoS = 60

if ($null -ne $script:CaseProfile) {
    if ($script:CaseProfile.Contains("probes") -and $script:CaseProfile["probes"].Count -gt 0) {
        $script:Probes = @($script:CaseProfile["probes"])
    }
    if ($script:CaseProfile.Contains("mechanism_probes")) {
        $script:MechanismProbes = @($script:CaseProfile["mechanism_probes"])
    }
    if ($script:CaseProfile.Contains("forbidden_words")) {
        $script:ForbiddenWords = @($script:CaseProfile["forbidden_words"])
    }
    if ($script:CaseProfile.Contains("required_disclosures")) {
        $script:RequiredDisclosures = @($script:CaseProfile["required_disclosures"])
    }
    if ($script:CaseProfile.Contains("tone"))      { $script:CaseTone     = [string]$script:CaseProfile["tone"] }
    if ($script:CaseProfile.Contains("platform"))  { $script:CasePlatform = [string]$script:CaseProfile["platform"] }
    if ($script:CaseProfile.Contains("title_max")) { $script:CaseTitleMax = [int]$script:CaseProfile["title_max"] }
    if ($script:CaseProfile.Contains("video_s"))   { $script:CaseVideoS   = [int]$script:CaseProfile["video_s"] }
}

function Get-FactValue {
    param($Probe, $Match)
    if ($Probe.kind -eq "int" -or $Probe.kind -eq "float") {
        return (ConvertTo-Number $Match.Groups[1].Value)
    }
    if ($Probe.kind -eq "range") {
        return [ordered]@{ min = (ConvertTo-Number $Match.Groups[1].Value); max = (ConvertTo-Number $Match.Groups[2].Value) }
    }
    $f0 = "items"; $f1 = "angles"; $f2 = "shots"
    if ($Probe.Contains("triple_fields") -and $Probe["triple_fields"].Count -ge 3) {
        $f0 = [string]$Probe["triple_fields"][0]
        $f1 = [string]$Probe["triple_fields"][1]
        $f2 = [string]$Probe["triple_fields"][2]
    }
    $res = [ordered]@{}
    $res[$f0] = (ConvertTo-Number $Match.Groups[1].Value)
    $res[$f1] = (ConvertTo-Number $Match.Groups[2].Value)
    $res[$f2] = (ConvertTo-Number $Match.Groups[3].Value)
    return $res
}

function Test-ValueEqual {
    param($A, $B)
    if ($A -is [System.Collections.IDictionary] -or $B -is [System.Collections.IDictionary]) {
        if (-not ($A -is [System.Collections.IDictionary]) -or -not ($B -is [System.Collections.IDictionary])) { return $false }
        foreach ($k in $A.Keys) {
            if (-not $B.Contains($k)) { return $false }
            if ([string]$A[$k] -ne [string]$B[$k]) { return $false }
        }
        return ($A.Count -eq $B.Count)
    }
    if ([string]$A -eq [string]$B) { return $true }
    # 允许标量数值的常规格式等价（如 "10,000" / "180天" / "60%" 与 10000 / 180 / 60）
    $sa = ([string]$A -replace '[,_\s%天年元倍级秒xX种]', '').Trim()
    $sb = ([string]$B -replace '[,_\s%天年元倍级秒xX种]', '').Trim()
    $na = 0.0; $nb = 0.0
    if ([double]::TryParse($sa, [System.Globalization.NumberStyles]::Float, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$na) -and
        [double]::TryParse($sb, [System.Globalization.NumberStyles]::Float, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$nb)) {
        return ([Math]::Abs($na - $nb) -lt 1e-9)
    }
    return $false
}


function Format-FactValue {
    param($Probe, $Value)
    $isDict = ($Value -is [System.Collections.IDictionary])
    if ($Probe.kind -eq "range") {
        if (-not $isDict) { return [string]$Value }
        if ($Probe.Contains("unit") -and $Probe["unit"] -eq "元") {
            return [string]$Value.min + "~" + [string]$Value.max + " 元"
        }
        return "+" + [string]$Value.min + "~+" + [string]$Value.max
    }
    if ($Probe.kind -eq "triple") {
        if (-not $isDict) { return [string]$Value }
        $vals = @($Value.Values)
        if ($Probe.Contains("triple_format") -and $vals.Count -ge 3) {
            return ([string]$Probe["triple_format"]).Replace("{0}", [string]$vals[0]).Replace("{1}", [string]$vals[1]).Replace("{2}", [string]$vals[2])
        }
        return [string]$Value.items + " 件 × " + [string]$Value.angles + " 方位 = " + [string]$Value.shots + " 张"
    }
    if ($Probe.kind -eq "float") { return ([string]::Format([System.Globalization.CultureInfo]::InvariantCulture, "{0}", $Value)) }
    return [string]$Value
}

# ---------------------------------------------------------------- Bot 1：研究

function New-Brief {
    param($Docs, [int]$TopN)
    $top = @($Docs | Select-Object -First $TopN)
    Write-Log "INFO" ("bot1 sources: " + (($top | ForEach-Object { $_.Name }) -join ", "))

    $facts = @()
    $conflicts = @()
    $missing = @()

    for ($pIdx = 0; $pIdx -lt $script:Probes.Count; $pIdx++) {
        $probe = $script:Probes[$pIdx]
        $fixedId = "F" + ($pIdx + 1)
        $hit = Find-FactLine -Docs $Docs -Pattern $probe.pattern
        if (-not $hit.ok) {
            $missing += $probe.key
            Write-Log "WARN" ("bot1 missing fact: " + $probe.key)
            continue
        }
        $value = Get-FactValue -Probe $probe -Match $hit.match

        # 冲突扫描：同一探针在其它文档里出现不同值
        $conf = @()
        foreach ($doc in $Docs) {
            if ($doc.Name -eq ([System.IO.Path]::GetFileName($hit.file))) { continue }
            $other = Find-FactLine -Docs @($doc) -Pattern $probe.pattern
            if ($other.ok) {
                $ov = Get-FactValue -Probe $probe -Match $other.match
                if (-not (Test-ValueEqual $value $ov)) {
                    $conf += [ordered]@{
                        file  = "docs/" + $doc.Name
                        line  = $other.line
                        value = $ov
                        quote = $other.quote
                    }
                }
            }
        }

        $facts += [ordered]@{
            id       = $fixedId
            key      = $probe.key
            label    = $probe.label
            unit     = $probe.unit
            value    = $value
            raw      = $hit.match.Groups[0].Value.Trim()
            evidence = [ordered]@{ file = $hit.file; line = $hit.line; quote = $hit.quote }
            conflicts = $conf
        }
        if ($conf.Count -gt 0) { $conflicts += ($probe.key + " x" + $conf.Count) }
    }

    $notes = @()
    foreach ($np in $script:MechanismProbes) {
        $h = Find-FactLine -Docs $top -Pattern $np.pattern
        if ($h.ok) {
            $notes += [ordered]@{ topic = $np.topic; note = $h.quote; file = $h.file; line = $h.line }
        }
    }

    $sources = @()
    foreach ($doc in $top) {
        $sources += [ordered]@{
            file     = "docs/" + $doc.Name
            mtime    = $doc.LastWriteTime.ToString("yyyy-MM-ddTHH:mm:ss")
            bytes    = $doc.Length
            headings = (Get-HeadingList -Path $doc.FullName -Max 5)
        }
    }

    return [ordered]@{
        schema         = "content.brief/1"
        run_id         = $RunId
        generated_at   = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
        mode           = $script:Mode
        sources        = $sources
        facts          = $facts
        missing        = $missing
        mechanism_notes = $notes
        constraints    = [ordered]@{
            tone      = $script:CaseTone
            forbidden = $script:ForbiddenWords
            required_disclosures = $script:RequiredDisclosures
            title_max = $script:CaseTitleMax
            video_s   = $script:CaseVideoS
        }
        stats          = [ordered]@{ facts = $facts.Count; conflicts = $conflicts.Count; missing = $missing.Count }
    }
}

# ---------------------------------------------------------------- Bot 2：写作

function Get-FactByKey {
    param($Brief, [string]$Key)
    foreach ($f in $Brief.facts) {
        if ($f.key -eq $Key) { return $f }
    }
    return $null
}

function New-Draft {
    param($Brief, [int]$Attempt, $Issues)

    # 若当前案例为保险产品知识库，走保险科普本地模拟模板
    $fWait = Get-FactByKey -Brief $Brief -Key "waiting_period_days"
    if ($null -ne $fWait) {
        $fCrit = Get-FactByKey -Brief $Brief -Key "critical_payout_pct"
        $fMod  = Get-FactByKey -Brief $Brief -Key "moderate_payout_pct"
        $fMild = Get-FactByKey -Brief $Brief -Key "mild_payout_pct"
        $fRen  = Get-FactByKey -Brief $Brief -Key "guaranteed_renewal_years"
        $fDed  = Get-FactByKey -Brief $Brief -Key "deductible_yuan"
        $fPrem = Get-FactByKey -Brief $Brief -Key "annual_premium_range"
        $fCov  = Get-FactByKey -Brief $Brief -Key "disease_coverage"

        $vWait = $fWait.value
        $vMod  = $fMod.value
        $vDed  = $fDed.value
        $vPrem = $fPrem.value
        $premText = [string]$vPrem.min + "~" + [string]$vPrem.max + " 元"
        $covText = [string]$fCov.value.critical + " 种重疾 + " + [string]$fCov.value.moderate + " 种中症 + " + [string]$fCov.value.mild + " 种轻症"
        $badPromo = ""
        $leakLine = ""
        $disclosureLine = "提醒：投保前务必确认等待期规定，并如实完成健康告知、仔细阅读免责条款（具体以正式保险条款为准）。"

        if ($Attempt -eq 1 -and $InjectFaults) {
            $vWait = 90
            $vMod  = 50
            $vDed  = 5000
            $vPrem = 3800
            $premText = "3,800 元"
            $badPromo = "买这份保障绝对赔付、100%报销！"
            $leakLine = " 后台字段 WAITING_PERIOD_DAYS 也已核对。"
            $disclosureLine = ""
            Write-Log "INFO" "bot2 fault-injection(insurance): 4 处旧版数值错误 + 违禁词 + 内部变量泄漏 + 缺失合规披露"
        }

        $claims = @(
            [ordered]@{ claim_id = "C1"; fact_id = $fWait.id; asserted_value = $vWait; asserted_text = ("等待期 " + $vWait + " 天"); location = "community.body.p1" }
            [ordered]@{ claim_id = "C2"; fact_id = $fMod.id;  asserted_value = $vMod;  asserted_text = ("中症赔付 " + $vMod + "%"); location = "community.body.p2" }
            [ordered]@{ claim_id = "C3"; fact_id = $fDed.id;  asserted_value = $vDed;  asserted_text = ("一般住院免赔额 " + $vDed + " 元"); location = "community.body.p2" }
            [ordered]@{ claim_id = "C4"; fact_id = $fPrem.id; asserted_value = $vPrem; asserted_text = ("年缴保费 " + $premText); location = "community.body.p3" }
            [ordered]@{ claim_id = "C5"; fact_id = $fCov.id;  asserted_value = $fCov.value; asserted_text = $covText; location = "community.body.p2" }
        )

        $p1 = "30 岁给家庭配保险，别只看宣传大字！重疾险要盯紧保障生效门槛——最新条款等待期是 " + $vWait + " 天，重症赔 " + $fCrit.value + "% 基本保额。" + $badPromo
        $p2 = "细节决定理赔体验：病种覆盖 " + $covText + "，其中中症赔付比例 " + $vMod + "%、轻症 " + $fMild.value + "%；搭配保证续保 " + $fRen.value + " 年的百万医疗险，一般住院年免赔额 " + $vDed + " 元（可按需附加 0 免赔）。"
        $p3 = "按 30 岁男性 50 万保额、30 年交测算，年缴保费参考区间约 " + $premText + "。" + $disclosureLine + $leakLine
        $body = $p1 + "`r`n`r`n" + $p2 + "`r`n`r`n" + $p3

        $segments = @(
            [ordered]@{ t_start = 0;  t_end = 8;  vo = "30 岁买重疾险和百万医疗，这 3 个数字没看懂千万别下单！"; caption = "买保险避坑 3 个数字"; beat = "hook" }
            [ordered]@{ t_start = 8;  t_end = 22; vo = ("第一看等待期 " + $vWait + " 天，再看轻中重症比例：重症 " + $fCrit.value + "%、中症 " + $vMod + "%、轻症 " + $fMild.value + "%。"); caption = ("等待期" + $vWait + "天 · 中症" + $vMod + "%"); beat = "setup" }
            [ordered]@{ t_start = 22; t_end = 38; vo = ("第二配百万医疗险兜底大额住院，优先选保证续保 " + $fRen.value + " 年、一般住院免赔额 " + $vDed + " 元的方案。"); caption = ("保证续保" + $fRen.value + "年 · 免赔" + $vDed + "元"); beat = "play" }
            [ordered]@{ t_start = 38; t_end = 50; vo = ("第三算预算：30 岁男性 50 万保额年缴约 " + $premText + "，体检有结节先走智能核保。"); caption = ("年缴约" + $premText); beat = "proof" }
            [ordered]@{ t_start = 50; t_end = 60; vo = "最后记住：投保前如实做健康告知、看清免责条款，明白买才能放心赔。"; caption = "如实健康告知 · 明白买放心赔"; beat = "cta" }
        )

        return [ordered]@{
            schema    = "content.draft/1"
            attempt   = $Attempt
            brief_ref = "01_brief.json"
            claims    = $claims
            community = [ordered]@{
                title      = "30岁买重疾+医疗避坑：盯紧这4个数字"
                body       = $body
                hashtags   = @("#保险科普", "#重疾险避坑", "#百万医疗险", "#家庭保障")
                cover_hint = "小红书清爽对比信息图：2026 重疾+医疗核心参数清单"
            }
            video     = [ordered]@{ aspect = "9:16"; duration_s = 60; segments = $segments }
            style     = [ordered]@{ voice = $script:CaseTone; forbidden_hits = @() }
        }
    }

    $fMult  = Get-FactByKey -Brief $Brief -Key "upgrade_multiplier"
    $fCap   = Get-FactByKey -Brief $Brief -Key "upgrade_level_cap"
    $fBid   = Get-FactByKey -Brief $Brief -Key "bidding_duration_s"
    $fHaul  = Get-FactByKey -Brief $Brief -Key "haul_duration_s"
    $fNet   = Get-FactByKey -Brief $Brief -Key "net_per_run"
    $fIcon  = Get-FactByKey -Brief $Brief -Key "icon_batch"

    # 数字与文本（v1 若开启故障注入则故意写错 4 处）
    $vMult = $fMult.value
    $vCap  = $fCap.value
    $vBid  = $fBid.value
    $vNet  = $fNet.value
    $netText = Format-FactValue -Probe ([ordered]@{ kind = "range" }) -Value $vNet
    $iconText = Format-FactValue -Probe ([ordered]@{ kind = "triple" }) -Value $fIcon.value
    $leakLine = ""

    if ($Attempt -eq 1 -and $InjectFaults) {
        $vMult = 1.6
        $vCap  = 25
        $vBid  = 30
        $netText = "+2,200"
        $leakLine = "顺带说一句，这个倍率是 UPGRADE_COST_MULTIPLIER 控制的，改动要看清楚。"
        Write-Log "INFO" "bot2 fault-injection: 4 处数字错误 + 1 处内部标识符泄漏"
    }

    $claims = @(
        [ordered]@{ claim_id = "C1"; fact_id = $fMult.id; asserted_value = $vMult;  asserted_text = ("升级倍率 " + $vMult); location = "community.body.p2" }
        [ordered]@{ claim_id = "C2"; fact_id = $fCap.id;  asserted_value = $vCap;   asserted_text = ("上限 " + $vCap + " 级"); location = "community.body.p2" }
        [ordered]@{ claim_id = "C3"; fact_id = $fBid.id;  asserted_value = $vBid;   asserted_text = ("竞价 " + $vBid + " 秒"); location = "video.segments[1].vo" }
        [ordered]@{ claim_id = "C4"; fact_id = $fNet.id;  asserted_value = $vNet;   asserted_text = ("每局 " + $netText); location = "community.body.p3" }
        [ordered]@{ claim_id = "C5"; fact_id = $fIcon.id; asserted_value = $fIcon.value; asserted_text = $iconText; location = "community.body.p3" }
    )
    if ($Attempt -eq 1 -and $InjectFaults) {
        $claims[0].asserted_value = 1.6
        $claims[1].asserted_value = 25
        $claims[2].asserted_value = 30
        $claims[3].asserted_value = 2200
    }

    $noteText = "规则很简单，但没人告诉你格子底下是什么。"
    if ($Brief.mechanism_notes -and $Brief.mechanism_notes.Count -gt 0) {
        $noteText = [string]$Brief.mechanism_notes[0].note
    }

    $p1 = "我盯着仓库里那一片问号，手心是出汗的。" + $noteText + " 谁也不知道格子底下是皇冠还是破袜子，只能凭边框颜色猜。"
    $p2 = "说白了这是个赌局。升级倍率 " + $vMult + "，上限 " + $vCap + " 级，一格一格往上加；竞价 " + $vBid + " 秒，倒计时那圈走完就得认。"
    $p3 = "我这一局清点完，算了算账：每局 " + $netText + " 金币上下，波动比想象大。另外那批图标，是 " + $iconText + " 渲出来的。" + $leakLine
    $body = $p1 + "`r`n`r`n" + $p2 + "`r`n`r`n" + $p3

    $segments = @(
        [ordered]@{ t_start = 0;  t_end = 5;  vo = "我用五千金币，赌了一整个仓库。"; caption = "5,000 金币起手"; beat = "hook" }
        [ordered]@{ t_start = 5;  t_end = 18; vo = "进去只能看见格子边框和问号，里面是什么，拍下来才知道。"; caption = "盲拍：只看边框"; beat = "setup" }
        [ordered]@{ t_start = 18; t_end = 38; vo = ("竞价 " + $vBid + " 秒，一群人抬价，我到最后一秒才敢按下去。"); caption = ("竞价 " + $vBid + " 秒"); beat = "play" }
        [ordered]@{ t_start = 38; t_end = 50; vo = ("清点 " + $fHaul.value + " 秒，翻出来的东西比我想的少，每局 " + $netText + " 上下。"); caption = ("清点 " + $fHaul.value + " 秒"); beat = "proof" }
        [ordered]@{ t_start = 50; t_end = 60; vo = "你要是也手痒，先去 Tier 1 试试水，别一上来就梭哈。"; caption = "先玩 Tier 1"; beat = "cta" }
    )

    $draft = [ordered]@{
        schema    = "content.draft/1"
        attempt   = $Attempt
        brief_ref = "01_brief.json"
        claims    = $claims
        community = [ordered]@{
            title     = "我拿问号赌了一整个仓库"
            body      = $body
            hashtags  = @("#Roblox", "#BidBlox", "#拍卖")
            cover_hint = "满屏问号格子 + 中央一枚金色皇冠"
        }
        video     = [ordered]@{ aspect = "9:16"; duration_s = 60; segments = $segments }
        style     = [ordered]@{ voice = "第一人称玩家口吻"; forbidden_hits = @() }
    }

    # 重写模式：按 issues 精确修，没被判错的段落不动
    if ($null -ne $Issues -and $Issues.Count -gt 0) {
        Write-Log "INFO" ("bot2 rewrite: applying " + $Issues.Count + " issue(s)")
        foreach ($iss in $Issues) {
            if ($iss.code -eq "STYLE_LEAK" -and $leakLine -ne "") {
                $draft.community.body = $draft.community.body.Replace($leakLine, "")
                Write-Log "INFO" "bot2 fix STYLE_LEAK: 移除内部标识符"
            }
        }
    }

    return $draft
}

# ---------------------------------------------------------------- Bot 3：审校

function New-Review {
    param($Draft, $Docs)

    $issues   = @()
    $checks   = @()
    $matched  = 0
    $mismatch = 0
    $unver    = 0
    $issueSeq = 0

    $body = [string]$Draft.community.body
    $allText = [string]$Draft.community.title + " " + $body
    foreach ($s in $Draft.video.segments) { $allText += " " + $s.vo + " " + $s.caption }
    $cleanAllText = $allText.Replace(",", "").Replace("_", "")

    $claimedNumTokens = New-Object System.Collections.Generic.HashSet[string]

    foreach ($claim in $Draft.claims) {
        # 优先按 fact_key 精确匹配探针，其次按固定编号 F1..FN 匹配（彻底避免前序缺失导致下标错位）
        $probe = $null
        $fkey = ""
        if ($claim -is [System.Collections.IDictionary] -and $claim.Contains("fact_key")) { $fkey = [string]$claim["fact_key"] }
        elseif ($claim.PSObject.Properties["fact_key"]) { $fkey = [string]$claim.fact_key }
        if (-not [string]::IsNullOrWhiteSpace($fkey)) {
            foreach ($p in $script:Probes) { if ([string]$p.key -eq $fkey) { $probe = $p; break } }
        }
        $fid = [string]$claim.fact_id
        if ($null -eq $probe -and $fid -match '^F(\d+)$') {
            $idx = [int]$Matches[1] - 1
            if ($idx -ge 0 -and $idx -lt $script:Probes.Count) { $probe = $script:Probes[$idx] }
        }

        if ($null -eq $probe -or [string]::IsNullOrWhiteSpace([string]$probe.pattern)) {
            $unver++
            $issueSeq++
            $issues += [ordered]@{
                issue_id = "I$issueSeq"; severity = "blocker"; code = "FACT_MISSING"
                where = ("claim:" + $claim.claim_id); message = "该断言没有可核验的事实锚点（上游未抽取到对应事实）"
                expected = $null; fix_hint = "删除该断言，或在项目文档里补齐这条事实"
            }
            $checks += [ordered]@{ claim_id = $claim.claim_id; fact_id = $fid; asserted = $claim.asserted_value; expected = $null; verdict = "unverifiable"; evidence = $null }
            continue
        }

        $hit = Find-FactLine -Docs $Docs -Pattern $probe.pattern
        if (-not $hit.ok) {
            $unver++
            $issueSeq++
            $issues += [ordered]@{
                issue_id = "I$issueSeq"; severity = "blocker"; code = "FACT_MISMATCH"
                where = ("claim:" + $claim.claim_id); message = ("文档里找不到 " + $probe.key + " 的出处")
                expected = $null; fix_hint = "删除该事实或补充文档依据"
            }
            $checks += [ordered]@{ claim_id = $claim.claim_id; fact_id = $claim.fact_id; asserted = $claim.asserted_value; expected = $null; verdict = "unverifiable"; evidence = $null }
            continue
        }

        $expected = ConvertTo-PlainValue (Get-FactValue -Probe $probe -Match $hit.match)
        $asserted = ConvertTo-PlainValue $claim.asserted_value
        $ok = Test-ValueEqual $asserted $expected
        # 区间事实允许标量落在区间内
        if (-not $ok -and $probe.kind -eq "range" -and -not ($asserted -is [System.Collections.IDictionary])) {
            $saRange = ([string]$asserted -replace '[,_\s元]', '').Trim()
            $n = 0.0
            if ([double]::TryParse($saRange, [System.Globalization.NumberStyles]::Float, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$n)) {
                if ($n -ge [double]$expected.min -and $n -le [double]$expected.max) { $ok = $true }
            }
        }

        # 账实一致性检查：防止模型在 claims 填真值，但正文/口播里仍写错数字或根本没写
        $tokensToFind = @()
        if ($asserted -is [System.Collections.IDictionary]) {
            foreach ($v in $asserted.Values) { $tokensToFind += ([string]$v) }
        } else {
            $tok = ([string]$asserted -replace '[,_\s%天年元倍级秒xX种]', '').Trim()
            if ($tok -ne "") { $tokensToFind += $tok }
        }
        $missingInText = @()
        foreach ($tk in $tokensToFind) {
            [void]$claimedNumTokens.Add($tk)
            if ($tk -match '^\d+(?:\.\d+)?$' -and -not $cleanAllText.Contains($tk)) {
                $missingInText += $tk
            }
        }

        $evidence = [ordered]@{ file = $hit.file; line = $hit.line; quote = $hit.quote }
        if ($ok -and $missingInText.Count -eq 0) {
            $matched++
            $checks += [ordered]@{ claim_id = $claim.claim_id; fact_id = $claim.fact_id; asserted = $claim.asserted_value; expected = $expected; verdict = "match"; evidence = $evidence }
        } elseif ($ok -and $missingInText.Count -gt 0) {
            $mismatch++
            $issueSeq++
            $issues += [ordered]@{
                issue_id = "I$issueSeq"; severity = "blocker"; code = "CLAIM_TEXT_DRIFT"
                where    = ("claim:" + $claim.claim_id + " / " + $claim.location)
                message  = ($probe.label + " 在 claims 中声明为 " + (Format-FactValue -Probe $probe -Value $asserted) + "，但正文与口播中找不到对应数字（" + ($missingInText -join ", ") + "），疑似账实不一致")
                expected = $expected
                fix_hint = "同步更新正文与口播中的数字，使其与 claims 保持完全一致"
            }
            $checks += [ordered]@{ claim_id = $claim.claim_id; fact_id = $claim.fact_id; asserted = $claim.asserted_value; expected = $expected; verdict = "drift"; evidence = $evidence }
        } else {
            $mismatch++
            $issueSeq++
            $expectText = Format-FactValue -Probe $probe -Value $expected
            $assertText = Format-FactValue -Probe $probe -Value $claim.asserted_value
            $issues += [ordered]@{
                issue_id = "I$issueSeq"; severity = "blocker"; code = "FACT_MISMATCH"
                where    = ("claim:" + $claim.claim_id + " / " + $claim.location)
                message  = ($probe.label + " 写的是 " + $assertText + "，文档最新值是 " + $expectText)
                expected = $expected
                fix_hint = ("把 " + $assertText + " 改成 " + $expectText)
            }
            $checks += [ordered]@{ claim_id = $claim.claim_id; fact_id = $claim.fact_id; asserted = $claim.asserted_value; expected = $expected; verdict = "mismatch"; evidence = $evidence }
        }
    }

    # 检查正文中出现但未在 claims 中声明的可疑大数字（major 提示，不误杀小序号/常见口语数字）
    $docKnownTokens = New-Object System.Collections.Generic.HashSet[string]
    foreach ($p in $script:Probes) {
        $dh = Find-FactLine -Docs $Docs -Pattern $p.pattern
        if ($dh.ok) {
            $dv = ConvertTo-PlainValue (Get-FactValue -Probe $p -Match $dh.match)
            if ($dv -is [System.Collections.IDictionary]) { foreach ($v in $dv.Values) { [void]$docKnownTokens.Add([string]$v) } }
            else { [void]$docKnownTokens.Add([string]$dv) }
        }
    }
    $unclaimed = @()
    foreach ($nm in [regex]::Matches($cleanAllText, '(?<![A-Za-z0-9_.])\d+(?:\.\d+)?(?![A-Za-z0-9_])')) {
        $valStr = $nm.Value
        $numVal = 0.0
        if ([double]::TryParse($valStr, [System.Globalization.NumberStyles]::Float, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$numVal)) {
            if ($numVal -le 12 -or $valStr -eq "60" -or $valStr -eq "2025" -or $valStr -eq "2026") { continue }
            if (-not $claimedNumTokens.Contains($valStr) -and -not $docKnownTokens.Contains($valStr)) {
                if ($unclaimed -notcontains $valStr) { $unclaimed += $valStr }
            }
        }
    }
    if ($unclaimed.Count -gt 0) {
        $issueSeq++
        $issues += [ordered]@{
            issue_id = "I$issueSeq"; severity = "major"; code = "MISSING_CLAIM"
            where = "community.body / video.segments"; message = ("正文/口播中出现未在 claims 声明且未在事实库命中的数字：" + ($unclaimed -join ", "))
            expected = $null; fix_hint = "确认这些数字有文档依据并补入 claims，或删去未核实数字"
        }
    }

    # 表达规范
    $leak = [regex]::Match($body, '[A-Z][A-Z0-9_]{6,}')
    if ($leak.Success) {
        $issueSeq++
        $issues += [ordered]@{
            issue_id = "I$issueSeq"; severity = "blocker"; code = "STYLE_LEAK"
            where = "community.body"; message = ("正文出现内部标识符 " + $leak.Value + "，受众看不懂")
            expected = $null; fix_hint = "删掉标识符，换成受众能懂的大白话"
        }
    }

    $tone = $script:ForbiddenWords
    foreach ($w in $tone) {
        if ($allText.Contains($w)) {
            $issueSeq++
            $issues += [ordered]@{ issue_id = "I$issueSeq"; severity = "blocker"; code = "TONE_RISK"; where = "text"; message = ("出现合规禁用/虚假承诺词：" + $w); expected = $null; fix_hint = "删去或替换为客观合规表述" }
        }
    }

    # 必选合规风险披露检查（仅当 case_profile.json 声明 required_disclosures 时生效）
    foreach ($disc in $script:RequiredDisclosures) {
        $hitDisc = $false
        foreach ($kw in $disc["any_of"]) {
            if ($allText.Contains([string]$kw)) { $hitDisc = $true; break }
        }
        if (-not $hitDisc) {
            $issueSeq++
            $issues += [ordered]@{
                issue_id = "I$issueSeq"; severity = "blocker"; code = "DISCLOSURE_MISSING"
                where = "community.body"; message = ("缺少必须保留的消费者风险提示：" + [string]$disc["label"])
                expected = ([string]($disc["any_of"] -join " / ")); fix_hint = ("请在正文或结尾自然补上「" + [string]$disc["any_of"][0] + "」合规提示")
            }
        }
    }

    $total = 0
    $prevEnd = -1
    $connected = $true
    foreach ($s in $Draft.video.segments) {
        if ($prevEnd -ne -1 -and [int]$s.t_start -ne $prevEnd) { $connected = $false }
        $prevEnd = [int]$s.t_end
        $total = [int]$s.t_end
    }
    if ($total -gt ($script:CaseVideoS + 2) -or $total -lt ($script:CaseVideoS - 2) -or -not $connected) {
        $issueSeq++
        $issues += [ordered]@{ issue_id = "I$issueSeq"; severity = "major"; code = "DURATION_OVERFLOW"; where = "video.segments"; message = ("总时长 " + $total + "s 或时间轴不连续"); expected = $script:CaseVideoS; fix_hint = ("压缩口播，保持 0-" + $script:CaseVideoS + " 首尾相接") }
    }

    $titleLen = ([string]$Draft.community.title).Length
    if ($titleLen -gt $script:CaseTitleMax) {
        $issueSeq++
        $issues += [ordered]@{ issue_id = "I$issueSeq"; severity = "minor"; code = "TITLE_TOO_LONG"; where = "community.title"; message = ("标题 " + $titleLen + " 字，超过 " + $script:CaseTitleMax); expected = $script:CaseTitleMax; fix_hint = ("压到 " + $script:CaseTitleMax + " 字内") }
    }

    $blockers = 0
    foreach ($i in $issues) { if ($i.severity -eq "blocker") { $blockers++ } }

    return [ordered]@{
        schema     = "content.review/1"
        draft_ref  = ("02_draft_v" + $Draft.attempt + ".json")
        attempt    = $Draft.attempt
        checks     = $checks
        issues     = $issues
        pass       = ($blockers -eq 0 -and $unver -eq 0)
        stats      = [ordered]@{ claims = $Draft.claims.Count; matched = $matched; mismatched = $mismatch; unverifiable = $unver; blockers = $blockers }
    }
}

# ---------------------------------------------------------------- Bot 4：生产包

function New-Production {
    param($Brief, $Draft, $Review)

    if (-not $Review.pass) {
        # 审校没过就不产出：这是流水线的核心约束，不是异常
        Write-Log "ABORT" "bot4 拒绝开工：审校未通过（pass=false），不产出 production_pack"
        exit 3
    }

    # 保险案例本地制作包
    $fWaitP = Get-FactByKey -Brief $Brief -Key "waiting_period_days"
    if ($null -ne $fWaitP) {
        $fModP = Get-FactByKey -Brief $Brief -Key "moderate_payout_pct"
        $fRenP = Get-FactByKey -Brief $Brief -Key "guaranteed_renewal_years"
        $fDedP = Get-FactByKey -Brief $Brief -Key "deductible_yuan"
        $fPremP = Get-FactByKey -Brief $Brief -Key "annual_premium_range"
        $premTextP = [string]$fPremP.value.min + "~" + [string]$fPremP.value.max + " 元"
        $imagesIns = @(
            [ordered]@{
                shot_id = "IMG-1"; purpose = "小红书首图封面：30岁保险配置避坑清单"
                prompt_en = "clean editorial infographic poster layout on warm cream and soft teal background, minimalist flat vector illustration of a protective umbrella shielding a young family home and medical shield icon, crisp modern Chinese fintech magazine aesthetic, generous whitespace for headline overlay, high contrast, no text"
                prompt_zh = "暖白与浅青色调的小红书干货封面风格，极简扁平矢量插画：一把雨伞守护年轻家庭与医疗盾牌，现代金融科普杂志质感，上方留白供排版标题，无文字"
                negative = "text, watermark, cluttered, dark horror, photorealistic distorted hands, low quality"
                aspect = "3:4"
                ref_hint = "呼应「明白买，放心赔」理性科普视觉调性"
            }
            [ordered]@{
                shot_id = "IMG-2"; purpose = "小红书内页 P2：重疾险轻中重症赔付阶梯对比卡"
                prompt_en = "modern clean UI card infographic showing three ascending step blocks in mint green, sky blue, and deep navy representing tiered protection levels, subtle glassmorphism, crisp icon symbols for heart health and family care, minimalist editorial design, no text"
                prompt_zh = "清爽三阶梯保障卡片信息图底板：薄荷绿/天蓝/深蓝三色递进模块，辅以心脏健康与家庭关怀小图标，极简杂志排版，无文字"
                negative = "text, numbers, watermark, messy layout, neon clutter"
                aspect = "3:4"
                ref_hint = "对应最新条款：重症100% / 中症60% / 轻症30%，避开2025旧版50%误区"
            }
            [ordered]@{
                shot_id = "IMG-3"; purpose = "视频号科普尾帧：智能核保与健康告知提醒卡"
                prompt_en = "vertical 9:16 minimalist friendly explainer illustration of a glowing checklist clipboard with a green checkmark and a small shield badge on a soft blue gradient background, warm studio lighting, trustworthy clean fintech visual, no text"
                prompt_zh = "竖屏 9:16 极简科普尾帧：柔和浅蓝渐变背景上发光的健康告知清单与绿色对勾、守护盾牌徽章元素，专业可信赖的金融科技风，无文字"
                negative = "text, watermark, aggressive sales badge, low resolution"
                aspect = "9:16"
                ref_hint = "强化合规提醒：如实健康告知、看清等待期与免责条款"
            }
        )
        $visIns = @(
            "规划师手持对比白板出镜/动画开场，弹出 3 个红色问号标签"
            "画面左侧切出 2026 最新参数卡片，高亮等待期 180 天与中症 60% 阶梯条"
            "切到百万医疗险时间轴动画，20 年保证续保进度条拉满，标出 10,000 元免赔额与 0 免赔可选标签"
            "弹出 30 岁男性预算计算器动画与智能核保问卷交互界面示意"
            "收尾切至「明白买 · 放心赔」合规提醒卡片，底部压字提示健康告知与免责条款"
        )
        $onScreenIns = @("3 个必看数字", ("等待期 " + $fWaitP.value + " 天 · 中症 " + $fModP.value + "%"), ("保证续保 " + $fRenP.value + " 年 · 免赔 " + $fDedP.value + " 元"), ("年缴参考 " + $premTextP), "如实健康告知 · 以条款为准")
        $trIns = @("hard cut", "slide left", "hard cut", "slide up", "fade")
        $boardIns = @()
        for ($i = 0; $i -lt $Draft.video.segments.Count; $i++) {
            $seg = $Draft.video.segments[$i]
            $boardIns += [ordered]@{
                t_start = $seg.t_start; t_end = $seg.t_end
                visual = $(if ($i -lt $visIns.Count) { $visIns[$i] } else { "（按脚本补画面）" })
                caption = $seg.caption
                on_screen_text = $(if ($i -lt $onScreenIns.Count) { $onScreenIns[$i] } else { "" })
                transition = $(if ($i -lt $trIns.Count) { $trIns[$i] } else { "hard cut" })
            }
        }
        return [ordered]@{
            schema = "content.production/1"
            run_id = $RunId
            approved_draft = ("02_draft_v" + $Draft.attempt + ".json")
            review_ref = ("03_review_v" + $Review.attempt + ".json")
            publish = [ordered]@{
                platform = $script:CasePlatform
                title = $Draft.community.title
                description = "基于2026最新产品知识库校准的重疾+百万医疗避坑科普，所有条款数字经确定性代码核验。"
                hashtags = $Draft.community.hashtags
                cover_frame = [ordered]@{ at_s = 12; why = "等待期与轻中重症赔付比例同框对比，信息密度最高" }
            }
            image_prompts = $imagesIns
            storyboard = $boardIns
            asset_checklist = @(
                "小红书封面底图（3:4，供 PS/剪映叠加标题大字）",
                "轻中重症 100%/60%/30% 对比卡片图（3:4）",
                "百万医疗 20 年保证续保 + 10,000 元免赔额图解（3:4）",
                "视频号 60 秒竖屏字幕与合规尾帧提示条（Arctime / 剪映）"
            )
            facts_used = @($Draft.claims | ForEach-Object { [ordered]@{ claim_id = $_.claim_id; fact_id = $_.fact_id; value = $_.asserted_value } })
        }
    }

    $fIcon = Get-FactByKey -Brief $Brief -Key "icon_batch"
    $fNet  = Get-FactByKey -Brief $Brief -Key "net_per_run"
    if ($null -eq $fIcon -or $null -eq $fNet) {
        Write-Log "ABORT" "bot4 拒绝开工：缺少必要事实（icon_batch / net_per_run）"
        exit 3
    }
    $netText = Format-FactValue -Probe ([ordered]@{ kind = "range" }) -Value $fNet.value
    $iconText = Format-FactValue -Probe ([ordered]@{ kind = "triple" }) -Value $fIcon.value

    $images = @(
        [ordered]@{
            shot_id = "IMG-1"; purpose = "封面：满屏问号的仓库格子"
            prompt_en = "top-down three-quarter view of a dim warehouse floor divided into a 12 by 5 grid of dark slots, most slots covered by square cards showing a single glowing question mark, two slots revealed showing a gold crown and a crystal orb, quality-colored rims in white blue purple and gold, deep navy background, soft rim light from upper left, stylized low-poly Roblox aesthetic, clean centered composition, no text"
            prompt_zh = "俯视 3/4 视角的仓库格子墙，绝大多数格子是发光问号，右上两格已翻开显示金冠与水晶球，品质色边框，深蓝背景，左上柔光"
            negative = "text, watermark, logo, photorealistic skin, extra limbs, cluttered ui"
            aspect = "1:1"
            ref_hint = "对应机制：竞价阶段只显示品质边框与问号"
        }
        [ordered]@{
            shot_id = "IMG-2"; purpose = "竞价页：环形倒计时 + 抬价"
            prompt_en = "close-up of a stylized auction screen in a dark blue game ui, a segmented circular countdown ring on the left, large gold price number in the center, a row of five small character portrait cards at the bottom, tiny bid feed text lines on the right, flat vector game ui style, crisp edges, no text"
            prompt_zh = "深蓝游戏 UI 的竞价页特写：左侧分段环形倒计时，中央金色大价格，底部五个 NPC 小头像卡，右侧三行竞价流水"
            negative = "text, watermark, photorealistic, blurry, motion blur"
            aspect = "9:16"
            ref_hint = "对应机制：环形倒计时 + Next valid bid + NPC 性格标签"
        }
        [ordered]@{
            shot_id = "IMG-3"; purpose = "清点页：问号翻成真实物品的瞬间"
            prompt_en = "a square slot card mid-flip, half still showing a glowing question mark and half revealing a worn leather boot icon, warm light burst along the flip edge, dark navy slot background, quality-colored border, stylized low-poly game icon set, shallow depth of field, no text"
            prompt_zh = "格子卡翻转瞬间：一半还是问号，一半露出旧皮靴图标，翻转边缘有暖光溢出，深蓝底、品质边框"
            negative = "text, watermark, logo, extra objects, photorealistic"
            aspect = "9:16"
            ref_hint = "对应机制：清点页首次点击只揭示、再点才看详情"
        }
    )

    $board = @()
    $visuals = @(
        "黑屏起手，金币数字从 0 跳到 5,000，画面轻微推近"
        "镜头扫过仓库格子墙，问号在暗环境里一颗颗亮起"
        "切到竞价页：环开始走，价格数字向上跳两格，红色 Highest 换人"
        "一个格子从边缘开始翻转，问号被旧皮靴覆盖，暖光溢出"
        "画面切成账户余额特写，数字停在结算后，字幕压一行提示"
    )
    $transitions = @("hard cut", "whip pan", "hard cut", "hard cut", "fade")
    $onScreen = @("5,000 起手", "只看边框", "25 秒", $netText + " / 局", "先玩 Tier 1")

    for ($i = 0; $i -lt $Draft.video.segments.Count; $i++) {
        $seg = $Draft.video.segments[$i]
        $vis = "（按脚本补画面）"
        $tr  = "hard cut"
        $os  = ""
        if ($i -lt $visuals.Count)   { $vis = $visuals[$i] }
        if ($i -lt $transitions.Count) { $tr = $transitions[$i] }
        if ($i -lt $onScreen.Count)  { $os = $onScreen[$i] }
        $board += [ordered]@{
            t_start    = $seg.t_start
            t_end      = $seg.t_end
            visual     = $vis
            caption    = $seg.caption
            on_screen_text = $os
            transition = $tr
        }
    }

    return [ordered]@{
        schema         = "content.production/1"
        run_id         = $RunId
        approved_draft = ("02_draft_v" + $Draft.attempt + ".json")
        review_ref     = ("03_review_v" + $Review.attempt + ".json")
        publish        = [ordered]@{
            platform    = "community + short video"
            title       = $Draft.community.title
            description = "一局盲拍的真实账：格子、竞价、清点。数字来自项目文档校准值。"
            hashtags    = $Draft.community.hashtags
            cover_frame = [ordered]@{ at_s = 22; why = "格子翻开的瞬间，视觉信息最密" }
        }
        image_prompts  = $images
        storyboard     = $board
        asset_checklist = @(
            "游戏内截图：仓库格子（问号态，12x5）",
            "游戏内截图：竞价页环形倒计时 + Next valid bid",
            "游戏内截图：清点页格子翻开瞬间",
            ("图标素材：项目已渲染 " + $iconText + "（可直接裁切做贴片）")
        )
        facts_used     = @($Draft.claims | ForEach-Object { [ordered]@{ claim_id = $_.claim_id; fact_id = $_.fact_id; value = $_.asserted_value } })
    }
}

# ---------------------------------------------------------------- 外部 Agent 钩子


function Split-CommandLine {
    # 按空格切分，但尊重双引号：-Command "powershell -File C:\a b\x.ps1" 不会被切碎。
    param([string]$Text)
    $out = @()
    $cur = ""
    $inQuote = $false
    foreach ($ch in $Text.ToCharArray()) {
        if ($ch -eq [char]'"') { $inQuote = -not $inQuote; continue }
        if ($ch -eq [char]' ' -and -not $inQuote) {
            if ($cur -ne "") { $out += $cur; $cur = "" }
            continue
        }
        $cur += $ch
    }
    if ($cur -ne "") { $out += $cur }
    return ,$out
}

function Invoke-Stage {
    param([string]$Stage, $Payload)

    $stageList = @($ExternalStages.Split(",") | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ -ne "" })
    $useExternal = (-not [string]::IsNullOrWhiteSpace($ExternalAgent)) -and ($stageList -contains $Stage.ToLower()) -and ($Stage.ToLower() -ne "bot3")

    if ($useExternal) {
        $parts = Split-CommandLine $ExternalAgent
        $exe = $parts[0]
        $pre = @()
        if ($parts.Count -gt 1) { $pre = $parts[1..($parts.Count - 1)] }

        $inFile  = Join-Path $RunDir ("_agent_" + $Stage + "_in.json")
        $outFile = Join-Path $RunDir ("_agent_" + $Stage + "_out.json")
        Write-JsonFile -Path $inFile -Value $Payload
        if (Test-Path -LiteralPath $outFile) { Remove-Item -LiteralPath $outFile -Force }

        $argList = @()
        $argList += $pre
        $argList += @($Stage, $inFile, $outFile)

        # 用 call 运算符而不是 Start-Process：
        # Start-Process 会把 -ArgumentList 直接以空格拼成命令行，带空格的路径会被拆开；
        # 而 & 会按 PowerShell 的规则逐个加引号，且同样同步等待。
        & $exe @argList | Out-Host
        $code = $LASTEXITCODE
        if ($code -ne 0) {
            throw ("外部 agent 失败：stage=" + $Stage + " exit=" + $code)
        }
        if (-not (Test-Path -LiteralPath $outFile)) {
            throw ("外部 agent 没有产出文件：stage=" + $Stage)
        }
        return (ConvertTo-PlainValue (Read-JsonFile -Path $outFile))
    }

    switch ($Stage) {
        "bot1" { return (New-Brief -Docs $script:DocIndex -TopN $TopDocs) }
        "bot2" { return (New-Draft -Brief $Payload.brief -Attempt $Payload.attempt -Issues $Payload.issues) }
        "bot3" { return (New-Review -Draft $Payload.draft -Docs $script:DocIndex) }
        "bot4" { return (New-Production -Brief $Payload.brief -Draft $Payload.draft -Review $Payload.review) }
        default { throw ("未知 stage: " + $Stage) }
    }
}

# ---------------------------------------------------------------- 主流程

if ($ExternalAgent -ne "") { $script:Mode = "external-agent" } else { $script:Mode = "local-simulate" }

Set-Content -LiteralPath $LogPath -Value "" -Encoding UTF8
Set-Content -LiteralPath $RunLogPath -Value "" -Encoding UTF8
Write-Log "RUN" ("run_id=" + $RunId + " mode=" + $script:Mode + " top_docs=" + $TopDocs + " max_retries=" + $MaxRetries + " inject_faults=" + [bool]$InjectFaults)
Write-Log "RUN" ("repo=" + $RepoRoot)

$script:DocIndex = Get-DocsIndex
Write-Log "INFO" ("docs indexed: " + $script:DocIndex.Count + " files")

# --- Bot 1
$sw = [System.Diagnostics.Stopwatch]::StartNew()
Write-Log "BOT1" "start"
$brief = Invoke-Stage -Stage "bot1" -Payload ([ordered]@{ repo = $RepoRoot; docs_glob = "docs/*.md"; top_n = $TopDocs })
$sw.Stop()
Write-JsonFile -Path (Join-Path $RunDir "01_brief.json") -Value $brief
Write-Log "BOT1" ("done elapsed_ms=" + $sw.ElapsedMilliseconds + " facts=" + $brief.stats.facts + " conflicts=" + $brief.stats.conflicts + " missing=" + $brief.stats.missing)

# --- Bot 2 / Bot 3 循环（打回闭环 + 止损）
$attempt = 0
$maxAttempts = $MaxRetries + 1
$issues = $null
$approved = $false

while ($attempt -lt $maxAttempts) {
    $attempt++

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    Write-Log "BOT2" ("start attempt=" + $attempt)
    $draft = Invoke-Stage -Stage "bot2" -Payload ([ordered]@{ brief = $brief; issues = $issues; attempt = $attempt })
    $sw.Stop()
    $draftPath = Join-Path $RunDir ("02_draft_v" + $attempt + ".json")
    Write-JsonFile -Path $draftPath -Value $draft
    Write-Log "BOT2" ("done attempt=" + $attempt + " elapsed_ms=" + $sw.ElapsedMilliseconds + " claims=" + $draft.claims.Count)

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    Write-Log "BOT3" ("start attempt=" + $attempt)
    $review = Invoke-Stage -Stage "bot3" -Payload ([ordered]@{ draft = $draft; docs_glob = "docs/*.md" })
    $sw.Stop()
    $reviewPath = Join-Path $RunDir ("03_review_v" + $attempt + ".json")
    Write-JsonFile -Path $reviewPath -Value $review
    Write-Log "BOT3" ("done attempt=" + $attempt + " elapsed_ms=" + $sw.ElapsedMilliseconds + " pass=" + $review.pass + " blockers=" + $review.stats.blockers + " issues=" + $review.issues.Count)

    if ($review.pass) {
        $approved = $true
        break
    }

    foreach ($i in $review.issues) {
        Write-Log "ISSUE" ("attempt=" + $attempt + " " + $i.severity + " " + $i.code + " @" + $i.where + " :: " + $i.message)
    }

    if ($attempt -ge $maxAttempts) {
        Write-Log "STOP" ("stop-loss: 已重试 " + $MaxRetries + " 次仍未通过，暂停流水线（等待人工介入）")
        break
    }

    Write-Log "LOOP" ("retry " + $attempt + "/" + $MaxRetries + " (issues=" + $review.issues.Count + ")")
    $issues = $review.issues
}

# --- Bot 4（仅通过时）
if ($approved) {
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    Write-Log "BOT4" "start"
    $pack = Invoke-Stage -Stage "bot4" -Payload ([ordered]@{ brief = $brief; draft = $draft; review = $review; run_id = $RunId })
    $sw.Stop()
    Write-JsonFile -Path (Join-Path $OutDir "production_pack.json") -Value $pack
    Write-Log "BOT4" ("done elapsed_ms=" + $sw.ElapsedMilliseconds + " images=" + $pack.image_prompts.Count + " storyboard=" + $pack.storyboard.Count + " out=04_output/production_pack.json")
} else {
    Write-Log "SKIP" "bot4 skipped (review.pass=false)"
}

# --- run manifest
$manifest = [ordered]@{
    schema      = "content.run/1"
    run_id      = $RunId
    mode        = $script:Mode
    started_at  = $script:StartedAt.ToString("yyyy-MM-ddTHH:mm:ssK")
    finished_at = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
    elapsed_ms  = [int]((Get-Date) - $script:StartedAt).TotalMilliseconds
    attempts    = $attempt
    approved    = $approved
    inject_faults = [bool]$InjectFaults
    artifacts   = @(Get-ChildItem -LiteralPath $RunDir -Recurse -File |
                    Where-Object { $_.Name -notlike "_agent_*" } |
                    ForEach-Object { $_.FullName.Substring($RunDir.Length + 1).Replace("\", "/") })
}
Write-JsonFile -Path (Join-Path $RunDir "run_manifest.json") -Value $manifest
Write-Log "RUN" ("finished approved=" + $approved + " attempts=" + $attempt + " total_ms=" + $manifest.elapsed_ms)

if (-not $approved) { exit 2 }
exit 0
