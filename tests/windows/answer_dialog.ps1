# Waits for a system dialog with this title, types into it and waits for it to close.
# Used by installed_app.mjs.
param([string]$Title, [string]$Keys)
$shell = New-Object -ComObject WScript.Shell
$seen = $false
for ($i = 0; $i -lt 120; $i++) {
  if ($shell.AppActivate($Title)) {
    $seen = $true
    # The dialog takes a moment to accept typing after its window appears.
    Start-Sleep -Seconds 3
    if ($shell.AppActivate($Title)) {
      if ($Keys -ne '{ESC}') { $shell.SendKeys('%n'); Start-Sleep -Milliseconds 500 }
      $shell.SendKeys($Keys)
      Start-Sleep -Seconds 3
      if (-not $shell.AppActivate($Title)) { exit 0 }
      Write-Output "The dialog '$Title' is still open; typing again."
    }
  } elseif ($seen) { exit 0 }
  Start-Sleep -Milliseconds 500
}
Write-Output "No dialog '$Title' was answered."
exit 1
