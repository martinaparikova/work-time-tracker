# Sledování pracovní doby

Program běží ve Windows jako ikona v systémové liště. Odpracovaný čas ukládá do souboru `working_hours.csv` ve stejné složce.

## Spuštění

Potřebuješ Python a dvě knihovny:

```
pip install pystray Pillow
pythonw time_tracker.pyw
```

Na liště jsou dvě ikony, hned vpravo od šipky u hodin:

- kulatá ikona spustí měření, za běhu dá pauzu a po pauze měření obnoví
- čtvercová ikona směnu ukončí a uloží

Pauza se do odpracované doby nepočítá. Poznámka je volitelná. Zkratka **Ctrl+Alt+T** měření spustí nebo ukončí. Pravým tlačítkem na ikoně jde otevřít CSV nebo program ukončit.

Soubor `working_hours.csv` je v UTF-8, sloupce jsou oddělené středníkem a hodiny mají desetinnou čárku, takže ho český Excel otevře přímo.

## Spuštění s Windows

Zabalený program `PracovniDoba.exe` se po prvním spuštění sám zapíše do spouštění Windows. Skript `time_tracker.pyw` se spouští zkratkou nebo příkazem výše.

## Balíček pro jiný počítač

Na počítači bez Pythonu stačí jeden soubor:

```
pip install pyinstaller
pyinstaller --noconsole --onefile --name PracovniDoba --icon app.ico --hidden-import pystray._win32 --hidden-import PIL._tkinter_finder time_tracker.pyw
```

Výsledek je `dist\PracovniDoba.exe`. Zkopíruj ho do složky, která na cílovém počítači zůstane, a spusť dvojklikem. Hodiny se ukládají vedle tohoto souboru.

Když Windows napíše, že aplikaci ochránil, zvol **Další informace** a potom **Přesto spustit**.
