; SPDX-License-Identifier: Apache-2.0
; Windows installer (NSIS), compiled by packaging/make_installer.py, which passes the /D values:
;   VERSION, NUMERIC_VERSION (four numbers), BUNDLE (the PyInstaller folder), OUT, NAME, TITLE, APP_ID, ICON
; Installs for the current user, so it needs no administrator. Silent: setup.exe /S, uninstall.exe /S.
; setup.exe /UPDATE is how the viewer updates itself (update_install.py): it waits for the viewer to close, shows only
; the progress, and opens the new version, or the old one if it fails.
; With /DCHANGES_ONLY it has no app in it, and installs what the viewer has put together in .update (updater/parts.py).
Unicode true
!include FileFunc.nsh
!include LogicLib.nsh
!include MUI2.nsh

!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}"

Name "${TITLE}"
OutFile "${OUT}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\${NAME}"
SetCompressor /SOLID lzma
BrandingText "${TITLE} ${VERSION}"

VIProductVersion "${NUMERIC_VERSION}"
VIAddVersionKey "ProductName" "${TITLE}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "${TITLE} installer"
VIAddVersionKey "LegalCopyright" "Apache-2.0"

Var Update ; 1 with /UPDATE

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${NAME}.exe"
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipInUpdate
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipInUpdate
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

!define OPEN_MESSAGE "${TITLE} is open. Close it, and then choose Retry.$\r$\n$\r$\nNothing has been changed yet."
!define FOLDER_MESSAGE "$INSTDIR holds another program ($9), so ${TITLE} cannot be \
installed there. Nothing was changed.$\r$\n$\r$\nChoose another folder. If these are the remains of an older \
${TITLE}, delete them first."

Function .onInit
  StrCpy $Update 0
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/UPDATE" $1
  ${IfNot} ${Errors}
    StrCpy $Update 1
    SetAutoClose true
  ${EndIf}
  ClearErrors
FunctionEnd

Function SkipInUpdate
  ${If} $Update == 1
    Abort ; this page only
  ${EndIf}
FunctionEnd

Function .onInstSuccess
  ${If} $Update == 1
    Exec '"$INSTDIR\${NAME}.exe"'
  ${EndIf}
FunctionEnd

; The new version is unpacked beside the old one, and they change places at the end, so that an installation that stops
; before (no space, a power cut) leaves the old version as it was.
!ifdef CHANGES_ONLY
  !define NEW "$INSTDIR\.update"
!else
  !define NEW "$INSTDIR\.new"
!endif
!define OLD "$INSTDIR\.old"

; $Done: whether the last of these steps worked. Not the error flag, which every test of it clears.
Var Done

; $Done is 0 while the viewer is open: Windows then lets nobody write to its program file.
!macro TryProgram
  StrCpy $Done 1
  ${If} ${FileExists} "$INSTDIR\${NAME}.exe"
    ClearErrors
    FileOpen $0 "$INSTDIR\${NAME}.exe" a
    ${If} ${Errors}
      StrCpy $Done 0
    ${Else}
      FileClose $0
    ${EndIf}
  ${EndIf}
!macroend

; A silent run stops with exit code 2, which a caller of the uninstaller only sees with _?= (see the README).
!macro WaitUntilClosed
  ${Do}
    !insertmacro TryProgram
    ${If} $Done == 1
      ${ExitDo}
    ${EndIf}
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${OPEN_MESSAGE}" /SD IDCANCEL IDRETRY +3
    RMDir /r "${NEW}"
    Abort "${TITLE} is open. Nothing was changed."
  ${Loop}
!macroend

; Moves the file or folder PART from one folder to another. A virus scanner may hold a new file for a moment, so it
; tries for ten seconds. A PART that is not there is no failure.
!macro Move PART FROM TO
  StrCpy $Done 1
  ${If} ${FileExists} "${FROM}\${PART}"
    ${For} $0 1 20
      ClearErrors
      Rename "${FROM}\${PART}" "${TO}\${PART}"
      ${If} ${Errors}
        StrCpy $Done 0
        Sleep 500
      ${Else}
        StrCpy $Done 1
        ${ExitFor}
      ${EndIf}
    ${Next}
  ${EndIf}
!macroend

; Deletes a folder, and tries for ten seconds, like Move. What is in use then stays, without an error.
!macro RemoveFolder FOLDER
  ${For} $0 1 20
    RMDir /r "${FOLDER}"
    ${IfNot} ${FileExists} "${FOLDER}\*.*"
      ${ExitFor}
    ${EndIf}
    Sleep 500
  ${Next}
!macroend

; What the viewer has put together and nobody installed: .update, or .update-... if it was not completed.
!macro RemoveUpdates
  RMDir /r "$INSTDIR\.update"
  FindFirst $0 $1 "$INSTDIR\.update-*"
  ${DoWhile} $1 != ""
    RMDir /r "$INSTDIR\$1"
    FindNext $0 $1
  ${Loop}
  FindClose $0
!macroend

; The same for one part of the swap, unless an earlier one failed. $2 names the first that did.
!macro Swap PART FROM TO WHAT
  ${If} $2 == ""
    !insertmacro Move "${PART}" "${FROM}" "${TO}"
    ${If} $Done == 0
      StrCpy $2 "${WHAT}"
    ${EndIf}
  ${EndIf}
!macroend

; Puts back what is in .old, in place of any new part. The program goes last: with it, the old version is complete.
; $Done is 0 if that failed: the rest is then still in .old.
Function RestoreOld
  StrCpy $Done 1
  ${If} ${FileExists} "${OLD}\_internal"
    !insertmacro RemoveFolder "$INSTDIR\_internal"
    !insertmacro Move "_internal" "${OLD}" "$INSTDIR"
  ${EndIf}
  ${If} $Done == 1
    !insertmacro Move "${NAME}.exe" "${OLD}" "$INSTDIR"
  ${EndIf}
FunctionEnd

; The viewer that has started this update is still closing: give it a minute before asking the user to close it.
Function WaitForViewer
  ${If} $Update == 1
    DetailPrint "Waiting for ${TITLE} to close"
    ${For} $1 1 120
      !insertmacro TryProgram
      ${If} $Done == 1
        ${ExitFor}
      ${EndIf}
      Sleep 500
    ${Next}
  ${EndIf}
FunctionEnd

; $2 = the product that $INSTDIR\uninstall.exe names in its version information, or nothing
!macro ReadUninstallerProduct
  StrCpy $2 ""
  StrCpy $3 "$INSTDIR\uninstall.exe"
  System::Call 'version::GetFileVersionInfoSizeW(w r3, p 0) i .r4'
  ${If} $4 <> 0
    System::Alloc $4
    Pop $5
    System::Call 'version::GetFileVersionInfoW(w r3, i 0, i r4, p r5) i .r6'
    ${If} $6 <> 0
      System::Call 'version::VerQueryValueW(p r5, w "\StringFileInfo\040904b0\ProductName", *p .r7, *i .r8) i .r6'
      ${If} $6 <> 0
        System::Call 'kernel32::lstrcpynW(w .r2, p r7, i 200)'
      ${EndIf}
    ${EndIf}
    System::Free $5
  ${EndIf}
!macroend

; $9 = the first name in $INSTDIR that would be deleted or overwritten, or (etc) that shows that the folder belongs to
; another program
!macro FindConflict NAME_THERE
  ${If} $9 == ""
  ${AndIf} ${FileExists} "$INSTDIR\${NAME_THERE}"
    StrCpy $9 "${NAME_THERE}"
  ${EndIf}
!macroend

; setup.exe /D=folder can name any folder. Stop if it holds another program. An installation of this app without its
; program file (an update or a first installation that was interrupted, a file taken by a virus scanner) can still be known
; by the program in .old, .new or .update, STIR's tables, the registry, its folder's name, or its uninstaller, which is
; all that "uninstall.exe /S _?=folder" leaves.
Var FolderChecked ; 1 once $INSTDIR is known to be free for this app: before that, nothing there may be deleted
Function StopInFolderOfAnotherProgram
  ReadRegStr $0 HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ${GetFileName} "$INSTDIR" $1
  !insertmacro ReadUninstallerProduct
  StrCpy $9 ""
  ${IfNot} ${FileExists} "$INSTDIR\${NAME}.exe"
  ${AndIfNot} ${FileExists} "${OLD}\${NAME}.exe"
  ${AndIfNot} ${FileExists} "$INSTDIR\.new\${NAME}.exe"
  ${AndIfNot} ${FileExists} "$INSTDIR\.update\${NAME}.exe"
  ${AndIfNot} ${FileExists} "$INSTDIR\_internal\stir_config"
  ${AndIf} $0 != $INSTDIR
  ${AndIf} $1 != "${NAME}"
  ${AndIf} $2 != "${TITLE}"
    !insertmacro FindConflict "_internal"
    !insertmacro FindConflict "etc"
    !insertmacro FindConflict "uninstall.exe"
    !insertmacro FindConflict ".new"
    !insertmacro FindConflict ".old"
    !insertmacro FindConflict ".update"
    !insertmacro FindConflict ".update-*"
  ${EndIf}
  ${If} $9 != ""
    MessageBox MB_OK|MB_ICONSTOP "${FOLDER_MESSAGE}" /SD IDOK
    Abort "$INSTDIR holds another program ($9). Nothing was changed."
  ${EndIf}
  StrCpy $FolderChecked 1
FunctionEnd

Section "Install"
  Call StopInFolderOfAnotherProgram
  Call WaitForViewer
  !insertmacro WaitUntilClosed
!ifndef CHANGES_ONLY
  RMDir /r "${NEW}"  ; left by one that was interrupted
  SetOutPath "${NEW}"
  ; the program first: with it, the next installation knows the folder if this one is interrupted
  File "${BUNDLE}\${NAME}.exe"
  File /r /x "${NAME}.exe" "${BUNDLE}\*"
!endif
  SetOutPath "$INSTDIR"  ; a folder in use cannot be moved
  !insertmacro WaitUntilClosed  ; it may have been opened meanwhile

  DetailPrint "Replacing the old version"
  ${IfNot} ${FileExists} "$INSTDIR\${NAME}.exe"
    Call RestoreOld ; the computer went off in the middle of an earlier swap
    ${If} $Done == 0
      MessageBox MB_OK|MB_ICONSTOP "An earlier update was interrupted, and the version you had could not be put back, \
perhaps because another program uses it. Restart the computer, and then try again." /SD IDOK
      Abort "The version you had could not be put back. It is still in ${OLD}."
    ${EndIf}
  ${EndIf}
!ifdef CHANGES_ONLY
  ; After the old version is back, and before anything of it is moved. Without _internal, an earlier swap was interrupted
  ; after moving it, and RestoreOld has deleted it.
  ${IfNot} ${FileExists} "${NEW}\${NAME}.exe"
  ${OrIfNot} ${FileExists} "${NEW}\_internal"
    RMDir "${OLD}" ; only if it is empty
    MessageBox MB_OK|MB_ICONSTOP "There is nothing to install here. Update ${TITLE} from inside the viewer, or \
download the whole installer." /SD IDOK
    Abort "There is nothing to install here."
  ${EndIf}
!endif
  ; What is left of the version before this one has to go first: RestoreOld would put it in place of the complete one.
  !insertmacro RemoveFolder "${OLD}"
  ${If} ${FileExists} "${OLD}\_internal"
  ${OrIf} ${FileExists} "${OLD}\${NAME}.exe"
    MessageBox MB_OK|MB_ICONSTOP "Another program uses a file in ${OLD}, which is left from an earlier update. \
The version you have was not changed. Restart the computer, and then try again." /SD IDOK
    Abort "Another program uses a file in ${OLD}. The version you have was not changed."
  ${EndIf}
  CreateDirectory "${OLD}"
  StrCpy $2 ""
  !insertmacro Swap "${NAME}.exe" "$INSTDIR" "${OLD}" "The old program file"
  !insertmacro Swap "_internal" "$INSTDIR" "${OLD}" "The old folder _internal"
  !insertmacro Swap "_internal" "${NEW}" "$INSTDIR" "The new folder _internal"
  !insertmacro Swap "${NAME}.exe" "${NEW}" "$INSTDIR" "The new program file" ; last: now the new version is complete
  ${If} $2 != ""
    Call RestoreOld
    ${If} $Done == 0
      MessageBox MB_OK|MB_ICONSTOP "$2 could not be moved, and the version you had could not be put back, perhaps \
because another program uses them. Restart the computer, and then try again." /SD IDOK
      Abort "$2 could not be moved. The version you had could not be put back. It is still in ${OLD}."
    ${EndIf}
    RMDir "${OLD}" ; only if it is empty
    RMDir /r "${NEW}"
    MessageBox MB_OK|MB_ICONSTOP "$2 could not be moved, perhaps because another program uses it. The version \
you had was put back. Restart the computer, and then try again." /SD IDOK
    Abort "$2 could not be moved. The version you had was put back."
  ${EndIf}
  RMDir /r "${OLD}"
  RMDir /r "${NEW}"
  !insertmacro RemoveUpdates

  WriteUninstaller "$INSTDIR\uninstall.exe"
  CreateShortcut "$SMPROGRAMS\${TITLE}.lnk" "$INSTDIR\${NAME}.exe"
  ; SHCNE_ASSOCCHANGED: Windows may otherwise keep showing the icon of an older version
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${TITLE}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "Robert Twyman Skelly"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\${NAME}.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Function .onInstFailed  ; such as a full disk while unpacking
  ${If} $FolderChecked != 1
    Return ; nothing in the folder of another program may be deleted
  ${EndIf}
  SetOutPath "$INSTDIR"  ; not .new, which could then not be deleted, and which the viewer would start in
  RMDir /r "${NEW}"
  ; After an update from inside the viewer, open the old version again: if it is complete, which it is when its program is
  ; in place, and not still open. A virus scanner may hold the program file for a moment.
  ${If} $Update == 1
  ${AndIf} ${FileExists} "$INSTDIR\${NAME}.exe"
    ${For} $1 1 10
      !insertmacro TryProgram
      ${If} $Done == 1
        Exec '"$INSTDIR\${NAME}.exe"'
        ${ExitFor}
      ${EndIf}
      Sleep 500
    ${Next}
  ${EndIf}
FunctionEnd

; Only what the installer wrote: never the whole folder, which might hold the user's files.
Section "Uninstall"
  !insertmacro WaitUntilClosed
  Delete "$INSTDIR\${NAME}.exe"
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\.new"
  !insertmacro RemoveUpdates
  RMDir /r "${OLD}"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\${TITLE}.lnk"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
SectionEnd
