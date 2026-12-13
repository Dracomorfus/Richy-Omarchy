@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Read-only navigation for the interactive Windows desktop.
if /i "%~1"=="windows" goto :windows
if /i not "%~1"=="controls" goto :usage
if /i not "%~2"=="-WindowId" goto :usage
set "RICHY_WINDOW=%~3"
powershell.exe -NoLogo -NoProfile -STA -Command ^
 "$ErrorActionPreference='Stop'; Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes; $id=0; if(-not [int]::TryParse($env:RICHY_WINDOW,[ref]$id) -or $id -le 0){exit 2};" ^
 "$root=[System.Windows.Automation.AutomationElement]::RootElement; $scope=[System.Windows.Automation.TreeScope]::Children; $match=New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NativeWindowHandleProperty,$id); $window=$root.FindFirst($scope,$match); if($null -eq $window){exit 3};" ^
 "$walker=[System.Windows.Automation.TreeWalker]::ControlViewWalker; $queue=New-Object System.Collections.Queue; $queue.Enqueue($window); $rows=@(); $count=0;" ^
 "while($queue.Count -and $count -lt 200){ $el=$queue.Dequeue(); $count++; $info=$el.Current; if($info.IsPassword){continue}; if(-not $info.IsOffscreen){ $rows+=[pscustomobject]@{WindowId=$id;ProcessId=$info.ProcessId;Control=$info.ControlType.ProgrammaticName;Name=$info.Name;AccessKey=$info.AccessKey;AutomationId=$info.AutomationId;Focused=$info.HasKeyboardFocus} }; $child=$walker.GetFirstChild($el); while($child -and ($count+$queue.Count -lt 200)){ $queue.Enqueue($child); $child=$walker.GetNextSibling($child) } }; ConvertTo-Json -Compress -InputObject $rows"
exit /b %errorlevel%
:windows
powershell.exe -NoLogo -NoProfile -STA -Command ^
 "$ErrorActionPreference='Stop'; Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes; $root=[System.Windows.Automation.AutomationElement]::RootElement; $wins=$root.FindAll([System.Windows.Automation.TreeScope]::Children,[System.Windows.Automation.Condition]::TrueCondition); $rows=@(foreach($win in $wins){$w=$win.Current; if($w.NativeWindowHandle -gt 0 -and -not $w.IsOffscreen -and -not $w.IsPassword){[pscustomobject]@{WindowId=$w.NativeWindowHandle; ProcessId=$w.ProcessId; Title=$w.Name}}}); ConvertTo-Json -Compress -InputObject $rows"
exit /b %errorlevel%
:usage
echo Use Richy.cmd windows or Richy.cmd controls -WindowId NUMBER
exit /b 2
