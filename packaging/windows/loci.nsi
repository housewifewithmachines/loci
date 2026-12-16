; The installer for Windows: for one person, without an administrator. Built by packaging/windows/build.sh, on Linux.
Unicode true
SetCompressor /SOLID lzma
!include MUI2.nsh
!include x64.nsh
!include WinVer.nsh
Name "Loci"
OutFile "${OUT}"
RequestExecutionLevel user
ManifestDPIAware true
InstallDir "$LOCALAPPDATA\Programs\Loci"
BrandingText "Loci ${VERSION}"
VIProductVersion "${NUMBER}.0"
VIAddVersionKey ProductName "Loci"
VIAddVersionKey FileDescription "Loci, your files remember"
VIAddVersionKey FileVersion "${VERSION}"
VIAddVersionKey ProductVersion "${VERSION}"
VIAddVersionKey LegalCopyright "Copyright (c) 2026 Kirsten Moelker. PolyForm Noncommercial 1.0.0."
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Loci"
!define RUN "Software\Microsoft\Windows\CurrentVersion\Run"
!define MUI_ICON "loci.ico"
!define MUI_UNICON "loci.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "side.bmp"
!define MUI_WELCOMEFINISHPAGE_BITMAP_STRETCH AspectFitHeight
!define MUI_FINISHPAGE_TITLE "$(FinishTitle)"
!define MUI_WELCOMEPAGE_TITLE "$(WelcomeTitle)"
!define MUI_WELCOMEPAGE_TEXT "$(WelcomeText)"
!define MUI_FINISHPAGE_RUN "$INSTDIR\python\pythonw.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS "-P -m loci open"
!define MUI_FINISHPAGE_RUN_TEXT "$(OpenNow)"
!define MUI_FINISHPAGE_TEXT "$(FinishText)"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Dutch"
LangString WelcomeTitle ${LANG_ENGLISH} "Your files remember"
LangString WelcomeTitle ${LANG_DUTCH} "Je bestanden weten het nog"
LangString WelcomeText ${LANG_ENGLISH} "Loci shows your own folders, and finds things by what you still know of them.$\r$\n$\r$\nYour files stay where they are. There is no account and no cloud. Everything Loci needs is in here, and only you get it: nothing else on this computer changes."
LangString WelcomeText ${LANG_DUTCH} "Loci laat je eigen mappen zien, en vindt dingen terug aan wat je er nog van weet.$\r$\n$\r$\nJe bestanden blijven staan waar ze staan. Er is geen account en geen cloud. Alles wat Loci nodig heeft zit hierin, en alleen jij krijgt het: verder verandert er niets op deze computer."
LangString FinishTitle ${LANG_ENGLISH} "Loci is ready"
LangString FinishTitle ${LANG_DUTCH} "Loci staat klaar"
LangString FinishText ${LANG_ENGLISH} "Loci is in your Start menu. The first time, it asks three short questions."
LangString FinishText ${LANG_DUTCH} "Loci staat in je Startmenu. De eerste keer stelt het drie korte vragen."
LangString OpenNow ${LANG_ENGLISH} "Open Loci"
LangString OpenNow ${LANG_DUTCH} "Loci openen"
LangString TooOld ${LANG_ENGLISH} "Loci needs Windows 10 or later, 64-bit."
LangString TooOld ${LANG_DUTCH} "Loci heeft Windows 10 of nieuwer nodig, 64-bits."
LangString Forget ${LANG_ENGLISH} "Your own files stay. Shall what Loci remembers go too: your favourites, links, earlier versions of documents and the search index?"
LangString Forget ${LANG_DUTCH} "Je eigen bestanden blijven. Mag ook weg wat Loci onthoudt: je favorieten, links, eerdere versies van documenten en de zoekindex?"
LangString Busy ${LANG_ENGLISH} "The previous version could not be put aside. Close Loci, and try again."
LangString Busy ${LANG_DUTCH} "De vorige versie kon niet opzij. Sluit Loci en probeer het opnieuw."

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "$(TooOld)" /SD IDOK
    Abort
  ${EndIf}
FunctionEnd

Section
  ; The old version stops and goes away as a whole, so that nothing of it stays behind among the new.
  ${If} ${FileExists} "$INSTDIR\python\python.exe"
    nsExec::Exec '"$INSTDIR\python\python.exe" -P -m loci stop'
    Pop $0
    RMDir /r "$INSTDIR\python"
    RMDir /r "$INSTDIR\app"
    ${If} ${FileExists} "$INSTDIR\python\python.exe"
      MessageBox MB_ICONSTOP "$(Busy)" /SD IDOK
      Abort
    ${EndIf}
  ${EndIf}
  SetOutPath "$INSTDIR"
  File /r "${TREE}\*.*"
  WriteUninstaller "$INSTDIR\Remove Loci.exe"
  SetOutPath "$INSTDIR\python"
  CreateShortcut "$SMPROGRAMS\Loci.lnk" "$INSTDIR\python\pythonw.exe" "-P -m loci open" "$INSTDIR\loci.ico" 0
  WriteRegStr HKCU "${RUN}" "Loci" '"$INSTDIR\python\pythonw.exe" -P -m loci open --quiet'
  WriteRegStr HKCU "${KEY}" "DisplayName" "Loci"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\loci.ico"
  WriteRegStr HKCU "${KEY}" "Publisher" "Loci"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Remove Loci.exe"'
  WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\Remove Loci.exe" /S'
  WriteRegDWORD HKCU "${KEY}" "EstimatedSize" ${SIZE}
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
  ; An update goes on where the old version was.
  Exec '"$INSTDIR\python\pythonw.exe" -P -m loci open --quiet'
SectionEnd

Section Uninstall
  nsExec::Exec '"$INSTDIR\python\python.exe" -P -m loci stop'
  Pop $0
  Delete "$SMPROGRAMS\Loci.lnk"
  DeleteRegValue HKCU "${RUN}" "Loci"
  DeleteRegKey HKCU "${KEY}"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\loci.ico"
  Delete "$INSTDIR\LICENSES.txt"
  Delete "$INSTDIR\Remove Loci.exe"
  RMDir "$INSTDIR"
  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "$(Forget)" /SD IDNO IDNO stays
  RMDir /r "$LOCALAPPDATA\Loci\data"
  RMDir /r "$LOCALAPPDATA\Loci\settings"
  RMDir "$LOCALAPPDATA\Loci"
  stays:
SectionEnd
