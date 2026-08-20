@echo off
setlocal EnableExtensions EnableDelayedExpansion

set "HERE=%~dp0"
set "EXENAME=SKShinoviVersus.exe"
set "BACKUP_SUFFIX=.UNBURGER_NOINTRO_ORIGINAL"
set "XDELTA=%HERE%bin\windows\xdelta3.exe"
set "STEAM_PATCH=%HERE%patches\steam\SKSV-NoIntro.patch"
set "STEAM_SOURCE_SHA_FILE=%HERE%patches\steam\source.sha256"
set "STEAM_OUTPUT_SHA_FILE=%HERE%patches\steam\output.sha256"
set "STEAM_CLEAN_SHA=ac2750fb305b832dd29036878cc3ee7ede962586211037e8583d180d75166435"
set "GOG_CLEAN_SHA=eee55ff31fdba544b785df41751a245c603688aa3153ac4fd492717dbe8e3bde"
set "GOG_LEGACY_QA6_SHA=37f6a4eaeebf590a25abfd075b42a0479db4126177a77c931beeb8018a6189c0"
set "STEAM_GAMEREL=steamapps\common\Senran Kagura Shinovi Versus"

if not "%~1"=="" (
  set "MODE=%~1"
  if /I not "!MODE!"=="apply" if /I not "!MODE!"=="status" if /I not "!MODE!"=="restore" goto :usage
)

goto :choose_edition

:choose_edition
echo.
echo Which version of the game do you have?
echo   1^) Steam
echo   2^) GOG
choice /C 12 /N /M "Choose 1 or 2: "
if errorlevel 2 set "EDITION=gog"
if errorlevel 1 if not errorlevel 2 set "EDITION=steam"

if not defined MODE goto :choose_action
goto :resolve_root

:choose_action
echo.
echo What do you want to do?
echo   1^) Apply No Intro
echo   2^) Check status
echo   3^) Restore original EXE
choice /C 123 /N /M "Choose 1, 2 or 3: "
if errorlevel 3 set "MODE=restore"
if errorlevel 2 if not errorlevel 3 set "MODE=status"
if errorlevel 1 if not errorlevel 2 set "MODE=apply"

goto :resolve_root

:resolve_root
if not "%~2"=="" (
  set "ROOT=%~2"
  if not exist "!ROOT!\%EXENAME%" (call :die "%EXENAME% not found in: !ROOT!" & exit /b 1)
) else (
  if /I "%EDITION%"=="steam" (call :autodetect_steam) else (call :autodetect_gog)
  if not defined ROOT (
    echo.
    echo The selected %EDITION% version was not found automatically.
    set /p "ROOT=Paste the main SENRAN KAGURA SHINOVI VERSUS game folder here: "
    if not exist "!ROOT!\%EXENAME%" (call :die "%EXENAME% not found in: !ROOT!" & exit /b 1)
  ) else (
    echo Found %EDITION% version: !ROOT!
  )
)

set "EXE=!ROOT!\%EXENAME%"
set "BACKUP=!EXE!!BACKUP_SUFFIX!"
set "TMP=!EXE!.UNBURGER_NOINTRO_TMP"

if /I "%EDITION%"=="steam" goto :steam_dispatch
goto :gog_dispatch

:steam_dispatch
if /I "%MODE%"=="status" goto :steam_status
if /I "%MODE%"=="apply" goto :steam_apply
if /I "%MODE%"=="restore" goto :steam_restore
goto :usage

:gog_dispatch
if /I "%MODE%"=="status" goto :gog_status
if /I "%MODE%"=="apply" goto :gog_apply
if /I "%MODE%"=="restore" goto :gog_restore
goto :usage

:steam_status
call :hash "%EXE%" EXE_HASH || exit /b 1
set "SOURCE_HASH=%STEAM_CLEAN_SHA%"
if exist "%STEAM_SOURCE_SHA_FILE%" (
  set /p "SOURCE_HASH="<"%STEAM_SOURCE_SHA_FILE%"
  set "SOURCE_HASH=!SOURCE_HASH: =!"
)
set "BACKUP_STATE=none"
if exist "%BACKUP%" (
  call :hash "%BACKUP%" BACKUP_HASH || exit /b 1
  if /I "!BACKUP_HASH!"=="!SOURCE_HASH!" (set "BACKUP_STATE=verified clean") else set "BACKUP_STATE=INVALID"
)
set "NOINTRO_STATE=UNKNOWN / MODIFIED"
if /I "!EXE_HASH!"=="!SOURCE_HASH!" set "NOINTRO_STATE=CLEAN - No Intro is NOT installed"

if /I "!NOINTRO_STATE!"=="UNKNOWN / MODIFIED" if exist "%STEAM_OUTPUT_SHA_FILE%" (
  set "OUTPUT_HASH="
  set /p "OUTPUT_HASH="<"%STEAM_OUTPUT_SHA_FILE%"
  set "OUTPUT_HASH=!OUTPUT_HASH: =!"
  if not "!OUTPUT_HASH!"=="" if /I "!EXE_HASH!"=="!OUTPUT_HASH!" set "NOINTRO_STATE=PATCHED - No Intro is installed"
)

if /I "!NOINTRO_STATE!"=="UNKNOWN / MODIFIED" if /I "!BACKUP_STATE!"=="verified clean" if exist "%STEAM_PATCH%" if exist "%XDELTA%" (
  set "STATUS_TMP=%TMP%.STATUS"
  if exist "!STATUS_TMP!" del /q "!STATUS_TMP!" >nul 2>&1
  "%XDELTA%" -d -s "%BACKUP%" "%STEAM_PATCH%" "!STATUS_TMP!" >nul 2>&1
  if not errorlevel 1 if exist "!STATUS_TMP!" (
    call :hash "!STATUS_TMP!" EXPECTED_PATCHED_HASH
    if /I "!EXE_HASH!"=="!EXPECTED_PATCHED_HASH!" set "NOINTRO_STATE=PATCHED - No Intro is installed"
  )
  if exist "!STATUS_TMP!" del /q "!STATUS_TMP!" >nul 2>&1
)

echo.
echo ========================================
echo No Intro state: !NOINTRO_STATE!
echo ========================================
echo Edition: STEAM
echo Game folder: !ROOT!
echo EXE SHA-256: !EXE_HASH!
if exist "%STEAM_PATCH%" (
  call :hash "%STEAM_PATCH%" PATCH_HASH || exit /b 1
  echo Steam delta SHA-256: !PATCH_HASH!
) else (
  echo Steam delta: MISSING
)
echo Backup: !BACKUP_STATE!
if exist "%BACKUP%" echo Backup SHA-256: !BACKUP_HASH!
exit /b 0
:steam_apply
if not exist "%XDELTA%" (call :die "bundled Windows xdelta3 is missing: %XDELTA%" & exit /b 1)
if not exist "%STEAM_PATCH%" (call :die "Steam No Intro delta is missing: %STEAM_PATCH%" & exit /b 1)
for %%F in ("%STEAM_PATCH%") do if %%~zF LEQ 0 (call :die "Steam No Intro delta is empty: %STEAM_PATCH%" & exit /b 1)
if exist "%TMP%" del /q "%TMP%" >nul 2>&1

if not exist "%BACKUP%" (
  call :verify_steam_source "%EXE%" || exit /b 1
  copy /b /y "%EXE%" "%BACKUP%" >nul || exit /b 1
  call :hash "%EXE%" H1 || exit /b 1
  call :hash "%BACKUP%" H2 || exit /b 1
  if /I not "!H1!"=="!H2!" (call :die "backup verification failed" & exit /b 1)
  echo Backup created: %BACKUP%
) else (
  call :verify_steam_source "%BACKUP%" || exit /b 1
  echo Using existing original backup: %BACKUP%
)

"%XDELTA%" -d -s "%BACKUP%" "%STEAM_PATCH%" "%TMP%"
if errorlevel 1 (call :die "bundled xdelta3 failed" & exit /b 1)
if not exist "%TMP%" (call :die "xdelta3 did not create output EXE" & exit /b 1)
for %%F in ("%TMP%") do if %%~zF LEQ 0 (call :die "xdelta3 created an empty output EXE" & exit /b 1)
call :verify_steam_output_optional "%TMP%" || exit /b 1
move /y "%TMP%" "%EXE%" >nul || exit /b 1
call :hash "%EXE%" EXE_HASH || exit /b 1
echo.
echo PASS: No Intro applied to the Steam version.
echo Patched EXE SHA-256: !EXE_HASH!
exit /b 0

:steam_restore
if not exist "%BACKUP%" (call :die "original backup not found: %BACKUP%" & exit /b 1)
call :verify_steam_source "%BACKUP%" || exit /b 1
if exist "%TMP%" del /q "%TMP%" >nul 2>&1
if exist "%EXE%" del /q "%EXE%" >nul 2>&1
move /y "%BACKUP%" "%EXE%" >nul || exit /b 1
call :hash "%EXE%" EXE_HASH || exit /b 1
echo.
echo PASS: original Steam EXE restored.
echo EXE SHA-256: !EXE_HASH!
exit /b 0

:gog_status
call :hash "%EXE%" EXE_HASH || exit /b 1
call :gog_bytes_state "%EXE%" GOG_STATE || exit /b 1
set "BACKUP_STATE=none"
if exist "%BACKUP%" (
  call :hash "%BACKUP%" BACKUP_HASH || exit /b 1
  if /I "!BACKUP_HASH!"=="%GOG_CLEAN_SHA%" (set "BACKUP_STATE=verified clean") else set "BACKUP_STATE=INVALID"
)
echo.
echo ========================================
if /I "!EXE_HASH!"=="%GOG_CLEAN_SHA%" if /I "!GOG_STATE!"=="clean-bytes" echo No Intro state: CLEAN - No Intro is NOT installed& goto :gog_status_tail
if /I "!EXE_HASH!"=="%GOG_LEGACY_QA6_SHA%" if /I "!GOG_STATE!"=="legacy-qa6" echo No Intro state: LEGACY QA6 - logos skipped, OP also skipped& goto :gog_status_tail
if /I "!GOG_STATE!"=="patched-keep-op" (
  if /I "!BACKUP_STATE!"=="verified clean" (echo No Intro state: PATCHED - No Intro installed, OP preserved) else echo No Intro state: PATCHED-LIKE - OP preserved, but clean backup is missing
  goto :gog_status_tail
)
echo No Intro state: UNKNOWN / MODIFIED
:gog_status_tail
echo ========================================
echo Edition: GOG
echo Game folder: !ROOT!
echo EXE SHA-256: !EXE_HASH!
echo Backup: !BACKUP_STATE!
exit /b 0
:gog_apply
call :hash "%EXE%" EXE_HASH || exit /b 1
call :gog_bytes_state "%EXE%" GOG_STATE || exit /b 1
if /I "!GOG_STATE!"=="patched-keep-op" (
  if not exist "%BACKUP%" (call :die "GOG EXE already has the keep-OP bytes, but the verified original backup is missing." & exit /b 1)
  call :verify_exact_sha "%BACKUP%" "%GOG_CLEAN_SHA%" "GOG backup/source EXE" || exit /b 1
  echo PASS: GOG No Intro ^(keep OP^) is already installed.
  exit /b 0
)
if /I not "!EXE_HASH!"=="%GOG_CLEAN_SHA%" if /I not "!EXE_HASH!"=="%GOG_LEGACY_QA6_SHA%" (call :die "unsupported/modified GOG EXE; refusing to patch it" & exit /b 1)

call :gog_make_clean_backup || exit /b 1
copy /b /y "%BACKUP%" "%TMP%" >nul || exit /b 1
call :gog_patch_keep_op "%TMP%" || exit /b 1
call :gog_bytes_state "%TMP%" GOG_TMP_STATE || exit /b 1
if /I not "!GOG_TMP_STATE!"=="patched-keep-op" (call :die "GOG keep-OP patch verification failed" & exit /b 1)
move /y "%TMP%" "%EXE%" >nul || exit /b 1
call :hash "%EXE%" EXE_HASH || exit /b 1
echo.
echo PASS: No Intro applied directly to the GOG version.
echo Startup logos are skipped; the normal OP is preserved.
echo Patched EXE SHA-256: !EXE_HASH!
exit /b 0

:gog_restore
if not exist "%BACKUP%" (call :die "original backup not found: %BACKUP%" & exit /b 1)
call :verify_exact_sha "%BACKUP%" "%GOG_CLEAN_SHA%" "GOG backup/source EXE" || exit /b 1
if exist "%TMP%" del /q "%TMP%" >nul 2>&1
if exist "%EXE%" del /q "%EXE%" >nul 2>&1
move /y "%BACKUP%" "%EXE%" >nul || exit /b 1
call :hash "%EXE%" EXE_HASH || exit /b 1
echo.
echo PASS: exact clean GOG EXE restored.
echo EXE SHA-256: !EXE_HASH!
exit /b 0

:gog_make_clean_backup
if exist "%BACKUP%" (
  call :verify_exact_sha "%BACKUP%" "%GOG_CLEAN_SHA%" "GOG backup/source EXE" || exit /b 1
  exit /b 0
)
if /I "%EXE_HASH%"=="%GOG_CLEAN_SHA%" (
  copy /b /y "%EXE%" "%BACKUP%" >nul || exit /b 1
  call :verify_exact_sha "%BACKUP%" "%GOG_CLEAN_SHA%" "GOG backup/source EXE" || exit /b 1
  exit /b 0
)
if /I "%EXE_HASH%"=="%GOG_LEGACY_QA6_SHA%" (
  copy /b /y "%EXE%" "%TMP%" >nul || exit /b 1
  call :gog_reconstruct_clean "%TMP%" || exit /b 1
  call :verify_exact_sha "%TMP%" "%GOG_CLEAN_SHA%" "reconstructed clean GOG EXE" || exit /b 1
  move /y "%TMP%" "%BACKUP%" >nul || exit /b 1
  exit /b 0
)
call :die "unsupported/modified GOG EXE; refusing to create a clean backup"
exit /b 1

:gog_bytes_state
set "%~2=unknown"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$b=[IO.File]::ReadAllBytes('%~1'); $eo=[byte[]](0xE8,0xBB,0xFF,0xF0,0xFF,0x6A,0x05,0xE8,0x04,0xED,0xEC,0xFF,0x83,0xC4,0x04,0x33,0xC0,0xC3,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC); $ep=[byte[]](0xE8,0xBB,0xFF,0xF0,0xFF,0x6A,0x00,0x6A,0x02,0xE8,0x12,0xED,0xEC,0xFF,0x6A,0x0A,0xE8,0xFB,0xEC,0xEC,0xFF,0x83,0xC4,0x0C,0x33,0xC0,0xC3,0xCC,0xCC,0xCC,0xCC,0xCC); function M($a,$o){for($i=0;$i -lt $a.Length;$i++){if($b[$o+$i] -ne $a[$i]){return $false}};return $true}; if((M $eo 0x184C10) -and $b[0x1842DE]-eq 0x6A -and $b[0x1842DF]-eq 0x0B){exit 10}; if((M $ep 0x184C10) -and $b[0x1842DE]-eq 0x6A -and $b[0x1842DF]-eq 0x0B){exit 11}; if((M $ep 0x184C10) -and $b[0x1842DE]-eq 0x6A -and $b[0x1842DF]-eq 0x0C){exit 12}; exit 13" >nul 2>&1
set "RC=%ERRORLEVEL%"
if "%RC%"=="10" set "%~2=clean-bytes"
if "%RC%"=="11" set "%~2=patched-keep-op"
if "%RC%"=="12" set "%~2=legacy-qa6"
exit /b 0

:gog_patch_keep_op
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$p='%~1';$b=[IO.File]::ReadAllBytes($p);$eo=[byte[]](0xE8,0xBB,0xFF,0xF0,0xFF,0x6A,0x05,0xE8,0x04,0xED,0xEC,0xFF,0x83,0xC4,0x04,0x33,0xC0,0xC3,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC);$ep=[byte[]](0xE8,0xBB,0xFF,0xF0,0xFF,0x6A,0x00,0x6A,0x02,0xE8,0x12,0xED,0xEC,0xFF,0x6A,0x0A,0xE8,0xFB,0xEC,0xEC,0xFF,0x83,0xC4,0x0C,0x33,0xC0,0xC3,0xCC,0xCC,0xCC,0xCC,0xCC);for($i=0;$i -lt $eo.Length;$i++){if($b[0x184C10+$i]-ne $eo[$i]){exit 21}};if($b[0x1842DE]-ne 0x6A -or $b[0x1842DF]-ne 0x0B){exit 22};for($i=0;$i -lt $ep.Length;$i++){$b[0x184C10+$i]=$ep[$i]};[IO.File]::WriteAllBytes($p,$b);exit 0" >nul 2>&1
if errorlevel 1 (call :die "direct GOG keep-OP patch failed or byte context did not match" & exit /b 1)
exit /b 0

:gog_reconstruct_clean
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$p='%~1';$b=[IO.File]::ReadAllBytes($p);$eo=[byte[]](0xE8,0xBB,0xFF,0xF0,0xFF,0x6A,0x05,0xE8,0x04,0xED,0xEC,0xFF,0x83,0xC4,0x04,0x33,0xC0,0xC3,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC,0xCC);$ep=[byte[]](0xE8,0xBB,0xFF,0xF0,0xFF,0x6A,0x00,0x6A,0x02,0xE8,0x12,0xED,0xEC,0xFF,0x6A,0x0A,0xE8,0xFB,0xEC,0xEC,0xFF,0x83,0xC4,0x0C,0x33,0xC0,0xC3,0xCC,0xCC,0xCC,0xCC,0xCC);for($i=0;$i -lt $ep.Length;$i++){if($b[0x184C10+$i]-ne $ep[$i]){exit 31}};if($b[0x1842DE]-ne 0x6A -or $b[0x1842DF]-ne 0x0C){exit 32};for($i=0;$i -lt $eo.Length;$i++){$b[0x184C10+$i]=$eo[$i]};$b[0x1842DF]=0x0B;[IO.File]::WriteAllBytes($p,$b);exit 0" >nul 2>&1
if errorlevel 1 (call :die "could not reconstruct the exact clean GOG EXE from legacy QA6" & exit /b 1)
exit /b 0

:autodetect_steam
set "ROOT="
for %%R in ("%ProgramFiles(x86)%\Steam" "%ProgramFiles%\Steam" "C:\Program Files (x86)\Steam" "C:\Program Files\Steam") do if not defined ROOT call :scan_steam_root "%%~R"
for /f "tokens=2,*" %%A in ('reg query "HKCU\Software\Valve\Steam" /v SteamPath 2^>nul ^| find /I "SteamPath"') do if not defined ROOT call :scan_steam_root "%%B"
for /f "tokens=2,*" %%A in ('reg query "HKLM\SOFTWARE\WOW6432Node\Valve\Steam" /v InstallPath 2^>nul ^| find /I "InstallPath"') do if not defined ROOT call :scan_steam_root "%%B"
for /f "tokens=2,*" %%A in ('reg query "HKLM\SOFTWARE\Valve\Steam" /v InstallPath 2^>nul ^| find /I "InstallPath"') do if not defined ROOT call :scan_steam_root "%%B"
for %%D in (C D E F G H I J K L M N O P Q R S T U V W X Y Z) do if not defined ROOT call :candidate "%%D:\SteamLibrary\%STEAM_GAMEREL%"
exit /b 0

:scan_steam_root
set "SR=%~1"
if "%SR%"=="" exit /b 0
call :candidate "%SR%\%STEAM_GAMEREL%"
if defined ROOT exit /b 0
set "VDF=%SR%\steamapps\libraryfolders.vdf"
if not exist "%VDF%" exit /b 0
for /f "usebackq tokens=4 delims=\"" %%L in (`findstr /I /C:"\"path\"" "%VDF%" 2^>nul`) do if not defined ROOT (
  set "LIB=%%L"
  set "LIB=!LIB:\\=\!"
  call :candidate "!LIB!\%STEAM_GAMEREL%"
)
exit /b 0

:autodetect_gog
set "ROOT="
for %%D in (C D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
  if not defined ROOT call :candidate "%%D:\GOG Games\Senran Kagura Shinovi Versus"
  if not defined ROOT call :candidate "%%D:\GOG Games\SENRAN KAGURA SHINOVI VERSUS"
  if not defined ROOT call :candidate "%%D:\Games\Senran Kagura Shinovi Versus"
  if not defined ROOT call :candidate "%%D:\Games\SENRAN KAGURA SHINOVI VERSUS"
  if not defined ROOT call :candidate "%%D:\Program Files (x86)\GOG Galaxy\Games\Senran Kagura Shinovi Versus"
  if not defined ROOT call :candidate "%%D:\Program Files (x86)\GOG Galaxy\Games\SENRAN KAGURA SHINOVI VERSUS"
)
exit /b 0

:candidate
set "CAND=%~1"
if exist "%CAND%\%EXENAME%" set "ROOT=%CAND%"
exit /b 0

:hash
set "%~2="
for /f "skip=1 tokens=*" %%H in ('certutil -hashfile "%~1" SHA256 2^>nul') do if not defined %~2 (
  set "HH=%%H"
  set "HH=!HH: =!"
  if not "!HH!"=="" set "%~2=!HH!"
)
if not defined %~2 (
  echo ERROR: could not calculate SHA-256 for: %~1 1>&2
  exit /b 1
)
exit /b 0

:verify_exact_sha
call :hash "%~1" ACTUAL || exit /b 1
if /I not "!ACTUAL!"=="%~2" (
  echo ERROR: %~3 SHA-256 mismatch. 1>&2
  echo Expected: %~2 1>&2
  echo Actual:   !ACTUAL! 1>&2
  exit /b 1
)
exit /b 0

:verify_steam_source
set "EXPECTED=%STEAM_CLEAN_SHA%"
if exist "%STEAM_SOURCE_SHA_FILE%" (
  set /p "EXPECTED="<"%STEAM_SOURCE_SHA_FILE%"
  set "EXPECTED=!EXPECTED: =!"
)
call :verify_exact_sha "%~1" "!EXPECTED!" "Steam source EXE"
exit /b %ERRORLEVEL%

:verify_steam_output_optional
if not exist "%STEAM_OUTPUT_SHA_FILE%" exit /b 0
set "EXPECTED="
set /p "EXPECTED="<"%STEAM_OUTPUT_SHA_FILE%"
set "EXPECTED=!EXPECTED: =!"
if "!EXPECTED!"=="" exit /b 0
call :verify_exact_sha "%~1" "!EXPECTED!" "Steam patched EXE"
exit /b %ERRORLEVEL%

:die
echo ERROR: %~1 1>&2
exit /b 1

:usage
echo Usage:
echo   no_intro.bat
echo   no_intro.bat apply   ["C:\path\to\Senran Kagura Shinovi Versus"]
echo   no_intro.bat status  ["C:\path\to\Senran Kagura Shinovi Versus"]
echo   no_intro.bat restore ["C:\path\to\Senran Kagura Shinovi Versus"]
echo.
echo Interactive mode asks Steam or GOG first, then the action.
exit /b 2
