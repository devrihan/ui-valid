@echo off
rem ---------------------------------------------------------------------------
rem  LOAM validator demo: one subject, one class-section, one exam.
rem  Opens a visible browser, runs the real UI flow, then opens report.html.
rem
rem  Usage:  demo.bat [subject] [grade-section] [exam] [students]
rem  e.g.    demo.bat
rem          demo.bat "Mathematics" "9-A" "Unit Test 1 2026-27" 5
rem          demo.bat "Science" "9-B" "Mid Term 2026-27" 0
rem  students = how many student detail pages to open (0 = all; default 5
rem             keeps the demo short).
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"

set "SUBJECT=%~1"
if "%SUBJECT%"=="" set "SUBJECT=Mathematics"
set "GRADESEC=%~2"
if "%GRADESEC%"=="" set "GRADESEC=9-A"
set "EXAM=%~3"
if "%EXAM%"=="" set "EXAM=Unit Test 1 2026-27"
set "STUDENTS=%~4"
if "%STUDENTS%"=="" set "STUDENTS=5"

if not exist ".venv\Scripts\python.exe" (
  echo [setup missing] Run first:
  echo   py -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
  echo   .venv\Scripts\python.exe -m playwright install chromium
  goto :fail
)
if not exist ".env" (
  echo [setup missing] .env not found. Copy .env.example to .env and set LOAM_USERNAME / LOAM_PASSWORD.
  goto :fail
)

for /f %%c in ('curl -s -o nul -w "%%{http_code}" --max-time 5 http://localhost:3000/login 2^>nul') do set "HTTP=%%c"
if not "%HTTP%"=="200" (
  echo [not running] The LOAM frontend did not answer on http://localhost:3000 - start it first ^(npm run dev^).
  goto :fail
)

echo.
echo  ===========================================================
echo   LOAM data validation demo
echo   Subject : %SUBJECT%
echo   Class   : %GRADESEC%
echo   Exam    : %EXAM%
echo   Students: %STUDENTS% detail pages ^(0 = all^)
echo  ===========================================================
echo.
echo  Watch the browser: login, filters, dashboard charts, exam page,
echo  Questions, Chapters, Students and student detail pages.
echo  The report opens automatically when it finishes.
echo.

".venv\Scripts\python.exe" -m loam_validator extract --subject "%SUBJECT%" --grade-section "%GRADESEC%" --exam "%EXAM%" --max-students %STUDENTS% --headed
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="0" (
  echo  Done. The report is open in your browser; its file:/// link is printed above.
) else (
  echo  Finished with exit code %RC% - see the messages above. A report and screenshots are still in the reports folder.
)
echo.
pause
exit /b %RC%

:fail
echo.
pause
exit /b 1
