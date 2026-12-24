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
# Ensaio de dez pontos no provedor descartável. Não automatiza a janela do Spotify.
$range = [Windows.Automation.Provider.IRangeValueProvider]$provider
if ($range.IsReadOnly -or $range.Minimum -ne 0 -or $range.Maximum -ne 1 -or
    $range.SmallChange -ne .1) { throw 'Propriedades inesperadas' }
$slider.Value = .20
$initial = $range.Value
try {
    $target = $initial - $range.SmallChange
    $setter.Invoke($provider, [object[]]@([double]$target))
    if ([Math]::Abs($range.Value - $target) -gt .000001) { throw 'Passo incorreto' }
} finally {
    $setter.Invoke($provider, [object[]]@([double]$initial))
}
if ($range.Value -ne $initial) { throw 'Falha na volta' }
Write-Output 'WPF 20 -> 10 -> 20'
