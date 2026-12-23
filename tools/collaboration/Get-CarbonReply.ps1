# Read only the specified conversation's public UI. No send, retry, or automatic approval.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$WindowTitle,
    [Parameter(Mandatory)][string]$Project,
    [Parameter(Mandatory)][string]$Marker,
    [Parameter(Mandatory)][string]$ReplyMarker,
    [int]$WaitSeconds = 0
)

function Resolve-CarbonReplyState {
    param(
        [Parameter(Mandatory)][object[]]$Items,
        [Parameter(Mandatory)][string]$Project,
        [Parameter(Mandatory)][string]$Marker,
        [Parameter(Mandatory)][string]$ReplyMarker
    )
    $projectFound = $carbon = $busy = $agent = $user = $waiting = $false
    $sent = 0
    $afterConversation = $false
    $reply = @()
    foreach ($item in $Items) {
        $c = $item.Cached
        $name = $c.Name
        if ($sent -and $name -eq 'Message input') { $afterConversation = $true }
        if ($name -ceq "Project: $Project") { $projectFound = $true }
        if ($name -cmatch '^Select model, current: Gemini Carbon High(\.|$)') { $carbon = $true }
        if ($name -in 'Cancel (Ctrl+D)', 'Agent working') { $busy = $true }
        if ($sent -and $name -match '^(Waiting for subagent|[1-9][0-9]* tasks? running)$') { $waiting = $true }
        if ($afterConversation) { continue }
        if ($c.ControlType -ne [System.Windows.Automation.ControlType]::Text) { continue }
        if ($name -ceq 'You said') {
            if ($sent) { throw '本条后已有新消息，请回原线程按轮次核对' }
            $user = $true
            continue
        }
        if ($name -ceq 'Agent said') {
            $user = $false
            if ($sent -eq 1) { $agent = $true; $waiting = $false }
            continue
        }
        if ($user -and $name.StartsWith($Marker, [StringComparison]::Ordinal)) { $sent++ }
        if ($agent -and $name.StartsWith($ReplyMarker, [StringComparison]::Ordinal)) {
            $reply += $name
        }
    }
    $reply = @($reply | Select-Object -Unique)
    if (!$projectFound -or !$carbon -or $sent -ne 1) {
        throw '工程、Carbon High 或本次用户消息无法唯一核实，回原窗口检查，勿重发'
    }
    if (!$busy -and !$waiting) {
        if ($reply.Count -ne 1) { throw '未见唯一的本次公开答复，回原线程检查结束或等待原因' }
        return @{
            Done = $true
            Text = $reply[0].Substring(0, [math]::Min(260, $reply[0].Length))
        }
    }
    return @{
        Done = $false
        Waiting = $waiting
        Busy = $busy
    }
}

Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$deadline = [datetime]::UtcNow.AddSeconds($WaitSeconds)
do {
    $windows = @(Get-Process -Name Antigravity -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -ceq $WindowTitle })
    if ($windows.Count -ne 1) { throw '窗口不唯一或标题已变，请核对原会话' }
    $window = [System.Windows.Automation.AutomationElement]::FromHandle($windows[0].MainWindowHandle)
    $cache = [System.Windows.Automation.CacheRequest]::new()
    $cache.Add([System.Windows.Automation.AutomationElement]::NameProperty)
    $cache.Add([System.Windows.Automation.AutomationElement]::ControlTypeProperty)
    $context = $cache.Activate()
    try {
        $items = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,
            [System.Windows.Automation.Condition]::TrueCondition)
    } finally { $context.Dispose() }
    $state = Resolve-CarbonReplyState -Items @($items) -Project $Project -Marker $Marker -ReplyMarker $ReplyMarker
    if ($state.Done) {
        return $state.Text
    }
    $left = ($deadline - [datetime]::UtcNow).TotalSeconds
    if ($left -le 0) {
        if ($state.Waiting) { return "$Marker 父会话等待子项，未收件" }
        return "$Marker 会话仍在运行，未收件"
    }
    Start-Sleep -Seconds ([math]::Min(15, [math]::Ceiling($left)))
} while ($true)
