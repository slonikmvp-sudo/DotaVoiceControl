Unicode true
Target amd64-unicode
Name "Dota Voice Control"
OutFile "${STAGE}/DotaVoiceControl.exe"
RequestExecutionLevel user
SilentInstall silent
Icon "${PROJECT}/assets/ui/app.ico"
VIProductVersion "1.1.1.0"
VIAddVersionKey "ProductName" "Dota Voice Control"
VIAddVersionKey "FileDescription" "Dota Voice Control"
VIAddVersionKey "FileVersion" "1.1.1"
VIAddVersionKey "LegalCopyright" "Dota Voice Control contributors"
!include "FileFunc.nsh"
Section
 SetOutPath "$EXEDIR"
 ${GetParameters} $0
 StrCmp $0 "/tray" 0 regular
 Exec '"$EXEDIR\runtime\pythonw.exe" "$EXEDIR\main.py" --tray'
 Goto done
 regular:
 Exec '"$EXEDIR\runtime\pythonw.exe" "$EXEDIR\main.py"'
 done:
 IfErrors 0 +2
 MessageBox MB_ICONSTOP "Не удалось запустить приложение. Проверьте установку."
SectionEnd
