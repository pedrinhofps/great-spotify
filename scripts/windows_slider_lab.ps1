# Provedor WPF isolado. Sem janela, cliente de musica ou teclado.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationFramework,PresentationCore,UIAutomationProvider,UIAutomationTypes
$slider = [Windows.Controls.Slider]::new()
$slider.Minimum = 0
$slider.Maximum = 1
$slider.SmallChange = .1
$slider.Value = .20
$peer = [Windows.Automation.Peers.SliderAutomationPeer]::new($slider)
$provider = $peer.GetPattern([Windows.Automation.Peers.PatternInterface]::RangeValue)
if ($provider -isnot [Windows.Automation.Provider.IRangeValueProvider]) { throw 'RangeValue' }
$setter = [Windows.Automation.Provider.IRangeValueProvider].GetMethod('SetValue')
foreach ($level in .19,.20,.28,0,.28) {
    $setter.Invoke($provider, [object[]]@([double]$level))
    if ($slider.Value -ne $level) { throw 'Leitura diferente' }
}
Write-Output 'WPF RangeValue 5/5'
