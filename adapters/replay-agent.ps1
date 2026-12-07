<#
.SYNOPSIS
    测试替身：不调用任何模型，但行为像"一个会改稿的写手"。

.DESCRIPTION
    第 1 次（attempt=1）故意写错 4 处数字 + 泄漏一个内部标识符；
    第 2 次（attempt=2）按 brief 里的真实事实改正、去掉泄漏。

    用途：
      * 在没有 API key / 不想烧额度的机器上验证"打回闭环"真的能跑通；
      * 作为适配器契约的回归测试（CI 也能跑）。
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)][string]$Stage,
    [Parameter(Mandatory = $true, Position = 1)][string]$InFile,
    [Parameter(Mandatory = $true, Position = 2)][string]$OutFile
)

$ErrorActionPreference = 'Stop'
$stage = $Stage.ToLower()

if ($stage -ne 'bot2') {
    throw ("replay-agent 只实现 bot2（模拟写手改稿）；收到 stage=" + $Stage)
}

$payload = Get-Content -LiteralPath $InFile -Raw -Encoding UTF8 | ConvertFrom-Json
$brief = $payload.brief
$jsonInLen = (Get-Item -LiteralPath $InFile).Length
$attempt = 1
if ($null -ne $payload.attempt) { $attempt = [int]$payload.attempt }

function Get-FactByKey {
    param($Brief, [string]$Key)
    foreach ($f in $Brief.facts) { if ($f.key -eq $Key) { return $f } }
    return $null
}

$fWait = Get-FactByKey -Brief $brief -Key 'waiting_period_days'
if ($null -ne $fWait) {
    $fCrit = Get-FactByKey -Brief $brief -Key 'critical_payout_pct'
    $fMod  = Get-FactByKey -Brief $brief -Key 'moderate_payout_pct'
    $fMild = Get-FactByKey -Brief $brief -Key 'mild_payout_pct'
    $fRen  = Get-FactByKey -Brief $brief -Key 'guaranteed_renewal_years'
    $fDed  = Get-FactByKey -Brief $brief -Key 'deductible_yuan'
    $fPrem = Get-FactByKey -Brief $brief -Key 'annual_premium_range'
    $fCov  = Get-FactByKey -Brief $brief -Key 'disease_coverage'

    $vWait = $fWait.value; $vMod = $fMod.value; $vDed = $fDed.value; $vPrem = $fPrem.value
    $premText = $vPrem.min.ToString() + '~' + $vPrem.max.ToString() + ' 元'
    $covText = $fCov.value.critical.ToString() + ' 种重疾 + ' + $fCov.value.moderate.ToString() + ' 种中症 + ' + $fCov.value.mild.ToString() + ' 种轻症'
    $badPromo = ''; $leak = ''
    $disclosure = '提醒：投保前务必确认等待期规定，并如实完成健康告知、仔细阅读免责条款（以正式保险条款为准）。'

    if ($attempt -le 1) {
        $vWait = 90; $vMod = 50; $vDed = 5000; $vPrem = 3800; $premText = '3,800 元'
        $badPromo = '买这份保障绝对赔付、100%报销！'
        $leak = ' 内部字段 WAITING_PERIOD_DAYS 也写进来了。'
        $disclosure = ''
    }

    $claims = @(
        [ordered]@{ claim_id = 'C1'; fact_id = $fWait.id; asserted_value = $vWait; asserted_text = ('等待期 ' + $vWait + ' 天'); location = 'community.body.p1' }
        [ordered]@{ claim_id = 'C2'; fact_id = $fMod.id;  asserted_value = $vMod;  asserted_text = ('中症赔付 ' + $vMod + '%'); location = 'community.body.p2' }
        [ordered]@{ claim_id = 'C3'; fact_id = $fDed.id;  asserted_value = $vDed;  asserted_text = ('一般住院免赔额 ' + $vDed + ' 元'); location = 'community.body.p2' }
        [ordered]@{ claim_id = 'C4'; fact_id = $fPrem.id; asserted_value = $vPrem; asserted_text = ('年缴保费 ' + $premText); location = 'community.body.p3' }
        [ordered]@{ claim_id = 'C5'; fact_id = $fCov.id;  asserted_value = $fCov.value; asserted_text = $covText; location = 'community.body.p2' }
    )
    $body = ("30 岁给家庭配保险，先盯紧 2026 最新条款：等待期 " + $vWait + " 天，重症赔 " + $fCrit.value + "%。" + $badPromo + "`r`n`r`n" +
             "病种覆盖 " + $covText + "，中症赔 " + $vMod + "%、轻症 " + $fMild.value + "%；搭配保证续保 " + $fRen.value + " 年的百万医疗，一般住院年免赔额 " + $vDed + " 元。`r`n`r`n" +
             "30 岁男性 50 万保额年缴参考约 " + $premText + "。" + $disclosure + $leak)
    $segments = @(
        [ordered]@{ t_start = 0;  t_end = 8;  vo = '30 岁配重疾险和百万医疗，这 3 个数字没看懂千万别下单！'; caption = '配保险必看 3 个数字'; beat = 'hook' }
        [ordered]@{ t_start = 8;  t_end = 22; vo = ('先看等待期 ' + $vWait + ' 天，中症赔付 ' + $vMod + '%、轻症 ' + $fMild.value + '%。'); caption = ('等待期' + $vWait + '天 · 中症' + $vMod + '%'); beat = 'setup' }
        [ordered]@{ t_start = 22; t_end = 38; vo = ('再看百万医疗：保证续保 ' + $fRen.value + ' 年，一般住院免赔额 ' + $vDed + ' 元。'); caption = ('续保' + $fRen.value + '年 · 免赔' + $vDed + '元'); beat = 'play' }
        [ordered]@{ t_start = 38; t_end = 50; vo = ('30 岁男性 50 万保额年缴约 ' + $premText + '，体检有异常先走智能核保。'); caption = ('年缴参考' + $premText); beat = 'proof' }
        [ordered]@{ t_start = 50; t_end = 60; vo = '投保前如实完成健康告知、看清免责条款，明白买才能放心赔。'; caption = '如实健康告知 · 明白买放心赔'; beat = 'cta' }
    )
    $draft = [ordered]@{
        schema = 'content.draft/1'; attempt = $attempt; brief_ref = '01_brief.json'; claims = $claims
        community = [ordered]@{ title = '30岁买重疾+医疗避坑：盯紧这4个数字'; body = $body; hashtags = @('#保险科普', '#重疾险避坑', '#百万医疗险', '#家庭保障'); cover_hint = '2026重疾+医疗核心参数对比卡' }
        video = [ordered]@{ aspect = '9:16'; duration_s = 60; segments = $segments }
        style = [ordered]@{ voice = '专业亲和的保险规划师大白话口吻'; forbidden_hits = @() }
    }
    $json = $draft | ConvertTo-Json -Depth 20
    [System.IO.File]::WriteAllText($OutFile, $json, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host ('[replay-agent] attempt=' + $attempt + ' wrote ' + $OutFile)
    $traceDir = Join-Path (Split-Path -Parent $OutFile) 'trace'
    if (-not (Test-Path -LiteralPath $traceDir)) { New-Item -ItemType Directory -Force -Path $traceDir | Out-Null }
    $tracePath = Join-Path $traceDir ($stage + '.jsonl')
    if ($attempt -le 1 -and (Test-Path -LiteralPath $tracePath)) { Remove-Item -LiteralPath $tracePath -Force }
    $stamp = (Get-Date).ToString('HH:mm:ss.fff')
    $issueCount = 0; if ($null -ne $payload.issues) { $issueCount = @($payload.issues).Count }
    $steps = @([ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'read'; text = ('[attempt ' + $attempt + '] 读入保险知识库 brief（' + $jsonInLen + ' 字节）') })
    if ($attempt -le 1) {
        $steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'plan'; text = '第 1 稿：模拟误用 2025 旧版条款数字（90天/50%/5000元/3800元）+ 绝对化违禁词 + 变量泄漏' }
        $steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'risk'; text = '预期触发 Bot3 保险合规闸门：FACT_MISMATCH + TONE_RISK + STYLE_LEAK' }
    } else {
        $steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'read'; text = ('收到 Bot3 合规打回意见，共 ' + $issueCount + ' 条') }
        $steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'plan'; text = ('按 2026 最新条款逐条修正（180天/60%/10000元/' + $premText + '），删去违禁词与内部字段并补齐合规提示') }
    }
    $steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'write'; text = ('写出 ' + (Split-Path -Leaf $OutFile) + '（' + $json.Length + ' 字符）') }
    foreach ($st in $steps) { [System.IO.File]::AppendAllText($tracePath, ($st | ConvertTo-Json -Compress -Depth 4) + "`n", (New-Object System.Text.UTF8Encoding($false))) }
    exit 0
}

$fMult = Get-FactByKey -Brief $brief -Key 'upgrade_multiplier'
$fCap  = Get-FactByKey -Brief $brief -Key 'upgrade_level_cap'
$fBid  = Get-FactByKey -Brief $brief -Key 'bidding_duration_s'
$fHaul = Get-FactByKey -Brief $brief -Key 'haul_duration_s'
$fNet  = Get-FactByKey -Brief $brief -Key 'net_per_run'
$fIcon = Get-FactByKey -Brief $brief -Key 'icon_batch'

foreach ($f in @($fMult, $fCap, $fBid, $fHaul, $fNet, $fIcon)) {
    if ($null -eq $f) { throw 'brief 缺少必要事实，replay-agent 无法构造稿件' }
}

$vMult = $fMult.value
$vCap  = $fCap.value
$vBid  = $fBid.value
$vNet  = $fNet.value

if ($attempt -le 1) {
    $vMult = 1.6
    $vCap  = 25
    $vBid  = 30
    $vNet  = 2200
    $netText = '+2,200'
    $leak = '顺带说一句，这个倍率是 UPGRADE_COST_MULTIPLIER 控制的，改动要看清楚。'
} else {
    $netText = '+' + $fNet.value.min + '~+' + $fNet.value.max
    $leak = ''
}

$iconText = ($fIcon.value.items.ToString() + ' 件 × ' + $fIcon.value.angles.ToString() + ' 方位 = ' + $fIcon.value.shots.ToString() + ' 张')

$claims = @(
    [ordered]@{ claim_id = 'C1'; fact_id = $fMult.id; asserted_value = $vMult; asserted_text = ('升级倍率 ' + $vMult); location = 'community.body.p2' }
    [ordered]@{ claim_id = 'C2'; fact_id = $fCap.id;  asserted_value = $vCap;  asserted_text = ('上限 ' + $vCap + ' 级'); location = 'community.body.p2' }
    [ordered]@{ claim_id = 'C3'; fact_id = $fBid.id;  asserted_value = $vBid;  asserted_text = ('竞价 ' + $vBid + ' 秒'); location = 'video.segments[1].vo' }
    [ordered]@{ claim_id = 'C4'; fact_id = $fNet.id;  asserted_value = $vNet;  asserted_text = ('每局 ' + $netText); location = 'community.body.p3' }
    [ordered]@{ claim_id = 'C5'; fact_id = $fIcon.id; asserted_value = $fIcon.value; asserted_text = $iconText; location = 'community.body.p3' }
)

$noteText = '规则很简单，但没人告诉你格子底下是什么。'
if ($brief.mechanism_notes -and @($brief.mechanism_notes).Count -gt 0) {
    $noteText = [string]$brief.mechanism_notes[0].note
}

$p1 = '我盯着仓库里那一片问号，手心是出汗的。' + $noteText + ' 谁也不知道格子底下是皇冠还是破袜子，只能凭边框颜色猜。'
$p2 = '说白了这是个赌局。升级倍率 ' + $vMult + '，上限 ' + $vCap + ' 级，一格一格往上加；竞价 ' + $vBid + ' 秒，倒计时那圈走完就得认。'
$p3 = '我这一局清点完，算了算账：每局 ' + $netText + ' 金币上下，波动比想象大。另外那批图标，是 ' + $iconText + ' 渲出来的。' + $leak
$body = $p1 + "`r`n`r`n" + $p2 + "`r`n`r`n" + $p3

$segments = @(
    [ordered]@{ t_start = 0;  t_end = 5;  vo = '我用五千金币，赌了一整个仓库。'; caption = '5,000 金币起手'; beat = 'hook' }
    [ordered]@{ t_start = 5;  t_end = 18; vo = '进去只能看见格子边框和问号，里面是什么，拍下来才知道。'; caption = '盲拍：只看边框'; beat = 'setup' }
    [ordered]@{ t_start = 18; t_end = 38; vo = ('竞价 ' + $vBid + ' 秒，一群人抬价，我到最后一秒才敢按下去。'); caption = ('竞价 ' + $vBid + ' 秒'); beat = 'play' }
    [ordered]@{ t_start = 38; t_end = 50; vo = ('清点 ' + $fHaul.value + ' 秒，翻出来的东西比我想的少，每局 ' + $netText + ' 上下。'); caption = ('清点 ' + $fHaul.value + ' 秒'); beat = 'proof' }
    [ordered]@{ t_start = 50; t_end = 60; vo = '你要是也手痒，先去 Tier 1 试试水，别一上来就梭哈。'; caption = '先玩 Tier 1'; beat = 'cta' }
)

$draft = [ordered]@{
    schema    = 'content.draft/1'
    attempt   = $attempt
    brief_ref = '01_brief.json'
    claims    = $claims
    community = [ordered]@{
        title      = '我拿问号赌了一整个仓库'
        body       = $body
        hashtags   = @('#Roblox', '#BidBlox', '#拍卖')
        cover_hint = '满屏问号格子 + 中央一枚金色皇冠'
    }
    video     = [ordered]@{ aspect = '9:16'; duration_s = 60; segments = $segments }
    style     = [ordered]@{ voice = '第一人称玩家口吻'; forbidden_hits = @() }
}

$json = $draft | ConvertTo-Json -Depth 20
[System.IO.File]::WriteAllText($OutFile, $json, (New-Object System.Text.UTF8Encoding($false)))
Write-Host ('[replay-agent] attempt=' + $attempt + ' wrote ' + $OutFile)

# ---- trace：替身决策记录（非模型思维链），按 attempt 累加保留 ----
$traceDir = Join-Path (Split-Path -Parent $OutFile) 'trace'
if (-not (Test-Path -LiteralPath $traceDir)) { New-Item -ItemType Directory -Force -Path $traceDir | Out-Null }
$tracePath = Join-Path $traceDir ($stage + '.jsonl')
if ($attempt -le 1 -and (Test-Path -LiteralPath $tracePath)) { Remove-Item -LiteralPath $tracePath -Force }
$stamp = (Get-Date).ToString('HH:mm:ss.fff')
$issueCount = 0
if ($null -ne $payload.issues) { $issueCount = @($payload.issues).Count }

$steps = @()
$steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'read'; text = ('[attempt ' + $attempt + '] 读入 ' + (Split-Path -Leaf $InFile) + '（' + $jsonInLen + ' 字节）') }
if ($attempt -le 1) {
    $steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'plan'; text = '第 1 稿：故意写入旧版/错误数字（1.6 / 25 / 30 / 2200）并在正文泄漏内部变量 UPGRADE_COST_MULTIPLIER' }
    $steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'risk'; text = '预期触发 Bot3 确定性审校：4 条 FACT_MISMATCH + 1 条 STYLE_LEAK，打回重写' }
} else {
    $steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'read'; text = ('收到 Bot3 审校打回意见 issues，共 ' + $issueCount + ' 条 blocker') }
    $steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'plan'; text = ('按打回位置逐条修正：升级倍率→' + $vMult + '、上限→' + $vCap + '、竞价→' + $vBid + 's、净收益→' + $netText + '，并移除内部标识符') }
}
$steps += [ordered]@{ t = $stamp; attempt = $attempt; source = 'derived'; kind = 'write'; text = ('写出 ' + (Split-Path -Leaf $OutFile) + '（' + $json.Length + ' 字符）') }
foreach ($st in $steps) {
    [System.IO.File]::AppendAllText($tracePath, ($st | ConvertTo-Json -Compress -Depth 4) + "`n", (New-Object System.Text.UTF8Encoding($false)))
}
