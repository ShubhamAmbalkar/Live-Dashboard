\
        @echo off
        powershell -NoProfile -ExecutionPolicy Bypass -Command ^
          "$p=Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -like '*app.py*' }; if($p){$p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }; Write-Host 'Solar dashboard stopped.'} else {Write-Host 'Solar dashboard is not running.'}"
        pause
