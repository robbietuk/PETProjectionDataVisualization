; SPDX-License-Identifier: Apache-2.0
; Windows installer (NSIS), compiled by packaging/make_installer.py, which passes the /D values:
;   VERSION, NUMERIC_VERSION (four numbers), BUNDLE (the PyInstaller folder), OUT, NAME, TITLE, APP_ID
; Installs for the current user, so it needs no administrator. Silent: setup.exe /S, uninstall.exe /S.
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

!define MUI_FINISHPAGE_RUN "$INSTDIR\${NAME}.exe"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

!define OPEN_MESSAGE "${TITLE} is open. Close it, and then choose Retry.$\r$\n$\r$\nNothing has been changed yet."
!define FOLDER_MESSAGE "$INSTDIR holds another program (_internal, etc or uninstall.exe), so ${TITLE} cannot be \
installed there. Nothing was changed.$\r$\n$\r$\nChoose another folder. If these are the remains of an older \
${TITLE}, delete them first."

; Only what the installer wrote: never the whole folder, which might hold the user's files.
; The program goes first: Windows refuses to delete it while it runs, and nothing has been changed by then.
; A silent run stops with exit code 2, which a caller of the uninstaller only sees with _?= (see the README).
!macro RemoveApp
  ${Do}
    ClearErrors
    Delete "$INSTDIR\${NAME}.exe"
    ${IfNot} ${Errors}
      ${ExitDo}
    ${EndIf}
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${OPEN_MESSAGE}" /SD IDCANCEL IDRETRY +2
    Abort "${TITLE} is open. Nothing was changed."
  ${Loop}
  RMDir /r "$INSTDIR\_internal"
!macroend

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

; setup.exe /D=folder can name any folder. Stop if another program's files there would be deleted or overwritten, or if
; its etc shows that the folder belongs to one. An installation of this app without its program file (an update that
; was interrupted, a file taken by a virus scanner) can still be known by the registry, its folder's name, STIR's tables
; or its uninstaller, which is all that "uninstall.exe /S _?=folder" leaves.
!macro StopInFolderOfAnotherProgram
  ReadRegStr $0 HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ${GetFileName} "$INSTDIR" $1
  !insertmacro ReadUninstallerProduct
  ${IfNot} ${FileExists} "$INSTDIR\${NAME}.exe"
  ${AndIfNot} ${FileExists} "$INSTDIR\_internal\stir_config"
  ${AndIf} $0 != $INSTDIR
  ${AndIf} $1 != "${NAME}"
  ${AndIf} $2 != "${TITLE}"
    ${If} ${FileExists} "$INSTDIR\_internal"
    ${OrIf} ${FileExists} "$INSTDIR\etc"
    ${OrIf} ${FileExists} "$INSTDIR\uninstall.exe"
      MessageBox MB_OK|MB_ICONSTOP "${FOLDER_MESSAGE}" /SD IDOK
      Abort "$INSTDIR holds another program. Nothing was changed."
    ${EndIf}
  ${EndIf}
!macroend

Section "Install"
  !insertmacro StopInFolderOfAnotherProgram
  ; an update must not leave files of the old version behind
  !insertmacro RemoveApp
  SetOutPath "$INSTDIR"
  ; the program first: with it, a second attempt after an interruption knows the folder
  File "${BUNDLE}\${NAME}.exe"
  File /r /x "${NAME}.exe" "${BUNDLE}\*"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  CreateShortcut "$SMPROGRAMS\${TITLE}.lnk" "$INSTDIR\${NAME}.exe"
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

Section "Uninstall"
  !insertmacro RemoveApp
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\${TITLE}.lnk"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
SectionEnd
