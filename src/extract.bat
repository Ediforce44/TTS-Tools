@echo off
cd /d "%~dp0"

:: path to directory which contains the input images
set "INPUT_DIR=./raw"
:: target directory in which the TTS-
set "OUTPUT_DIR=./result"

:: extract command
set "FORMAT=png"
set "SHAPE=rectangle"
set "THRESHOLD_LAB=12"
set "THRESHOLD_GRAY=70"
set "MIN_AREA=0.02"
set "ROWS=6"
set "SHRINK=10"
set "PORTRAIT="         &REM Set this to 1 if you want to use this option
set "PROTRAIT_CC="      &REM Set this to 1 if you want to use this option
set "ROTATE="           &REM Set this to 1 if you want to use this option

:: resize command
set "WIDTH=970"
set "HEIGHT="
set "RATIO=poker"
set "INTERPOLATION=area"

:: preprocess command
set "OVERLAY="          &REM Set this to the path of an image you want to overlay on each extracted card
set "ALPHA_MASK="       &REM Set this to the path of an gray image you want to use as an alpha mask on each extracted card
set "BLACK_CORRECTION=0"

:: build command
set "ROW_WIDTH=10"
set "COLUMN_HEIGHT=7"
set "HIDDEN_BACK="      &REM Set this to the path of an image you want to use as hidden back for each deck
set "BACKGROUND_RED=0"
set "BACKGROUND_GREEN=0"
set "BACKGROUND_BLUE=0"

:: temp directories
set "EXTRACT_DIR=./ex"
set "RESIZE_DIR=./re"
set "PREPROCESS_DIR=./pp"

if not "%~1"=="" set "INPUT_DIR=%~1"
if not "%~2"=="" set "OUTPUT_DIR=%~2"

:: ===== extract arguments =====
set "EXTRACT_ARGS="%INPUT_DIR%" "%EXTRACT_DIR%""
set "EXTRACT_ARGS=%EXTRACT_ARGS% --format %FORMAT% --shape %SHAPE%"
set "EXTRACT_ARGS=%EXTRACT_ARGS% --threshold-lab %THRESHOLD_LAB% --threshold-gray %THRESHOLD_GRAY%"
set "EXTRACT_ARGS=%EXTRACT_ARGS% --min-area %MIN_AREA% --rows %ROWS% --shrink %SHRINK%"
if defined PORTRAIT    set "EXTRACT_ARGS=%EXTRACT_ARGS% --portrait"
if defined PORTRAIT_CC set "EXTRACT_ARGS=%EXTRACT_ARGS% --portrait-cc"
if defined ROTATE      set "EXTRACT_ARGS=%EXTRACT_ARGS% --rotate"

:: ===== resize arguments =====
set "RESIZE_ARGS="%EXTRACT_DIR%" "%RESIZE_DIR%""
set "RESIZE_ARGS=%RESIZE_ARGS% --format %FORMAT% --interpolation %INTERPOLATION%"
if defined WIDTH  set "RESIZE_ARGS=%RESIZE_ARGS% --width %WIDTH%"
if defined HEIGHT (set "RESIZE_ARGS=%RESIZE_ARGS% --height %HEIGHT%") else (set "RESIZE_ARGS=%RESIZE_ARGS% --ratio %RATIO%")

:: ===== preprocess arguments =====
set "PREPROCESS_ARGS="%RESIZE_DIR%" "%PREPROCESS_DIR%""
set "PREPROCESS_ARGS=%PREPROCESS_ARGS% --format %FORMAT% --black-correction %BLACK_CORRECTION%"
if defined OVERLAY    set "PREPROCESS_ARGS=%PREPROCESS_ARGS% --overlay "%OVERLAY%""
if defined ALPHA_MASK set "PREPROCESS_ARGS=%PREPROCESS_ARGS% --alpha-mask "%ALPHA_MASK%""

:: ===== build arguments =====
set "BUILD_ARGS="%PREPROCESS_DIR%" "%OUTPUT_DIR%""
set "BUILD_ARGS=%BUILD_ARGS% --format %FORMAT% --row-width %ROW_WIDTH% --column-height %COLUMN_HEIGHT%"
set "BUILD_ARGS=%BUILD_ARGS% --background %BACKGROUND_RED% %BACKGROUND_GREEN% %BACKGROUND_BLUE%"
if defined HIDDEN_BACK set "BUILD_ARGS=%BUILD_ARGS% --hidden-back "%HIDDEN_BACK%""

:: ===== execute =====
python extract_cards.py extract     %EXTRACT_ARGS%      || goto :error
python extract_cards.py resize      %RESIZE_ARGS%       || goto :error
rmdir /s /q "%EXTRACT_DIR%"
python extract_cards.py preprocess  %PREPROCESS_ARGS%   || goto :error
rmdir /s /q "%RESIZE_DIR%"
python extract_cards.py build       %BUILD_ARGS%        || goto :error
rmdir /s /q "%PREPROCESS_DIR%"

echo Done.
pause
exit /b 0

:error
echo An error occured.
pause
exit /b 1