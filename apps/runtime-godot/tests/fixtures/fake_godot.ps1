param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$RemainingArgs
)

if ($RemainingArgs -contains "--version") {
    Write-Output "4.6.3.stable.official.7d41c59c4"
    exit 0
}

$exitCode = 0
if ($env:BUDDY_FAKE_GODOT_EXIT_CODE) {
    $exitCode = [int]$env:BUDDY_FAKE_GODOT_EXIT_CODE
}
Write-Output "fake_godot: requested exit $exitCode"
exit $exitCode
