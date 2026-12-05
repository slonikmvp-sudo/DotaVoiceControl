Unicode true
Target amd64-unicode
Name "Dota Voice Control"
OutFile "${OUT}/DotaVoiceControl-Setup-x64.exe"
InstallDir "$LOCALAPPDATA\Programs\DotaVoiceControl"
RequestExecutionLevel user
SetCompressor zlib
Icon "${PROJECT}/assets/ui/app.ico"
UninstallIcon "${PROJECT}/assets/ui/app.ico"
VIProductVersion "1.2.0.0"
VIAddVersionKey "ProductName" "Dota Voice Control"
VIAddVersionKey "FileDescription" "Установка Dota Voice Control"
VIAddVersionKey "FileVersion" "1.2.0"
VIAddVersionKey "LegalCopyright" "Dota Voice Control contributors"
!include "MUI2.nsh"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\DotaVoiceControl.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Запустить Dota Voice Control"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"
!macro checkRunning
 System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\DotaVoiceControl.Session") p.r0'
 StrCmp $0 0 done
 System::Call 'kernel32::CloseHandle(p r0)'
 MessageBox MB_OK|MB_ICONEXCLAMATION "Завершите Dota Voice Control через меню значка в трее." /SD IDOK
 Abort
 done:
!macroend
Function .onInit
 !insertmacro checkRunning
FunctionEnd
Function un.onInit
 !insertmacro checkRunning
FunctionEnd
Section
 SetShellVarContext current
 SetOutPath "$INSTDIR"
 File /r "${STAGE}/*"
 WriteUninstaller "$INSTDIR\Uninstall.exe"
 CreateShortcut "$SMPROGRAMS\Dota Voice Control.lnk" "$INSTDIR\DotaVoiceControl.exe"
 CreateShortcut "$DESKTOP\Dota Voice Control.lnk" "$INSTDIR\DotaVoiceControl.exe"
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\DotaVoiceControl" "DisplayName" "Dota Voice Control"
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\DotaVoiceControl" "DisplayVersion" "1.2.0"
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\DotaVoiceControl" "DisplayIcon" "$INSTDIR\DotaVoiceControl.exe"
 WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\DotaVoiceControl" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd
Section "Uninstall"
 SetShellVarContext current
 Delete "$DESKTOP\Dota Voice Control.lnk"
 Delete "$SMPROGRAMS\Dota Voice Control.lnk"
 DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "DotaVoiceControl"
 DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\DotaVoiceControl"
 !include "${MANIFEST}"
 Delete "$INSTDIR\Uninstall.exe"
 RMDir "$INSTDIR"
SectionEnd
