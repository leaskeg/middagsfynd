@echo off
rem Dubbelklicka nar du har tid att svara pa ICA:s "ar du manniska?" (ungefar en halvtimme).
rem Laser sortimentet, skickar upp prisfilen och bygger om sajten.
cd /d "%~dp0"
python -m middagsfynd.ica_sortiment || goto fel
git add data/ica_sortiment.json || goto fel
git commit -m "ICA-sortimentet" -- data/ica_sortiment.json || goto fel
git pull --rebase --autostash || goto fel
git push || goto fel
gh workflow run weekly.yml || goto fel
echo.
echo Klart. Sajten byggs om, det tar ungefar 25 minuter.
pause
exit /b 0
:fel
echo.
echo Nagot gick fel, se ovan.
pause
exit /b 1
