# Waits for a system dialog with this title, types into it and leaves. Used by installed_app.mjs.
param([string]$Title, [string]$Keys)
$shell = New-Object -ComObject WScript.Shell
for ($i = 0; $i -lt 120; $i++) {
  if ($shell.AppActivate($Title)) {
    Start-Sleep -Milliseconds 1500
    $shell.SendKeys($Keys)
    exit 0
  }
  Start-Sleep -Milliseconds 500
}
exit 1
