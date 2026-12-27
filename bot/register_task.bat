@echo off
schtasks /create /f /tn "streak3" /sc weekly /d MON,TUE,WED,THU,FRI /st 22:00 /tr "\"%~dp0run.bat\""
pause
