# Leitura apenas. Não imprimir textos do player.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type 'using System; using System.Runtime.InteropServices; public static class WindowState { [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h); [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); }'
$windows = @(Get-Process Spotify | Where-Object {
    $_.MainWindowHandle -ne [IntPtr]::Zero -and $_.Path -eq (Join-Path $env:APPDATA Spotify\Spotify.exe)
})
if ($windows.Count -ne 1) { throw 'Janela de desktop indisponível ou ambígua.' }
$handle = $windows[0].MainWindowHandle
$root = [Windows.Automation.AutomationElement]::FromHandle($handle)
Write-Output "minimized=$([WindowState]::IsIconic($handle)) foreground=$([WindowState]::GetForegroundWindow() -eq $handle) version=$($windows[0].FileVersion)"
# O provedor Chromium pode iniciar a árvore somente após o primeiro acesso.
$slider = [Windows.Automation.PropertyCondition]::new(
    [Windows.Automation.AutomationElement]::ControlTypeProperty,
    [Windows.Automation.ControlType]::Slider)
for ($i=0; $i -lt 8; $i++) {
    if ($root.FindFirst([Windows.Automation.TreeScope]::Descendants, $slider)) { break }
    Start-Sleep -Milliseconds 250
}
foreach ($view in 'RawViewCondition','ControlViewCondition') {
    $nodes = $root.FindAll([Windows.Automation.TreeScope]::Subtree,
        [Windows.Automation.Automation]::$view)
    Write-Output "$view count=$($nodes.Count)"
    foreach ($node in $nodes) {
        $info = $node.Current
        if ($info.ControlType -ne [Windows.Automation.ControlType]::Slider -and
            $info.Name -notmatch 'volume|silenciar|mute|som do player|conectar a um dispositivo|connect to a device|neste computador|this computer') { continue }
        $patterns = $node.GetSupportedPatterns().ProgrammaticName -replace 'PatternIdentifiers.Pattern',''
        $out = [ordered]@{type=$info.ControlType.ProgrammaticName
            volumeLabel=($info.Name -match 'volume|silenciar|mute')
            explicitLocal=($info.Name -match 'neste computador|this computer')
            idPresent=[bool]$info.AutomationId
            enabled=$info.IsEnabled; offscreen=$info.IsOffscreen; patterns=($patterns -join ',')}
        if ($patterns -contains 'RangeValue') {
            $range=$node.GetCurrentPattern([Windows.Automation.RangeValuePattern]::Pattern).Current
            if ($range.Minimum -ne 0 -or $range.Maximum -ne 1) { continue }
            foreach ($prop in 'Value','Minimum','Maximum','SmallChange','LargeChange','IsReadOnly') {
                $out[$prop]=$range.$prop
            }
        }
        if ($patterns -contains 'Value') {
            $value=$node.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern).Current
            $out['readonly']=$value.IsReadOnly
            if ($value.Value -match '^\d+(?:[.,]\d+)?%?$') { $out['numeric']=$value.Value }
        }
        if ($patterns -contains 'Toggle') {
            $out['toggle']=$node.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Current.ToggleState
        }
        ConvertTo-Json -Compress $out
    }
}
Write-Output "peakMiB=$([math]::Round((Get-Process -Id $PID).PeakWorkingSet64/1MB,2))"
