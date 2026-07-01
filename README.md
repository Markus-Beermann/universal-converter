# Universal Converter

Universal Converter ist ein kleiner lokaler Medienkonverter für macOS. Ich habe den Konverter gebaut, damit ich für alltägliche Video-, Audio-, Bild- und Poster-PDF-Konvertierungen nicht immer auf externe Programme oder Online-Konverter ausweichen muss.

Die App läuft lokal im Browser über einen kleinen Flask-Server. Dateien bleiben auf dem eigenen Rechner, außer der Ausgabeordner wird bewusst über iCloud oder einen anderen lokalen Sync-Dienst synchronisiert.

## Funktionen

- Drag-and-drop Upload für eine oder mehrere Dateien.
- Lokale Videokonvertierung und Full-HD-Komprimierung mit FFmpeg.
- Warteschlangenartiger Videoexport nach `Universal Converter Export`.
- Optionaler ZIP-Export für komprimierte Videos.
- Größen-Vorschau für MP4, AVI und MOV.
- Audio- und Bildkonvertierung.
- Poster-PDF-Erstellung aus Bildern.
- macOS-Starter per Doppelklick ohne sichtbares Terminalfenster.
- `App schließen` Button im Frontend und separate `Universal Converter schließen.app`.

## Unterstützte Formate

Video-Eingabe und -Ausgabe umfasst MP4, MOV, AVI, MKV, WEBM, FLV, WMV, M4V, 3GP, TS und OGV.

Audio-Eingabe und -Ausgabe umfasst MP3, WAV, AAC, FLAC, OGG, M4A, WMA, OPUS, AIFF und AMR.

Bild-Eingabe und -Ausgabe umfasst JPG, JPEG, PNG, WEBP, HEIC, HEIF, AVIF, BMP, TIFF, GIF und ICO. Einige Bildformate hängen von Pillow und pillow-heif ab.

## Voraussetzungen

- macOS
- Python 3.12
- FFmpeg
- Python-Pakete aus `Universal Converter/requirements.txt`

Python-Abhängigkeiten installieren:

```bash
python3 -m pip install -r "Universal Converter/requirements.txt"
```

FFmpeg mit Homebrew installieren:

```bash
brew install ffmpeg
```

## Starten

Doppelklick auf:

- `Universal Converter starten.app`

Der Starter startet den Flask-Server im Hintergrund und öffnet:

```text
http://127.0.0.1:5050
```

Die App schließen mit:

- dem `App schließen` Button im Browser
- `Universal Converter schließen.app`

## Start Aus Dem Terminal

```bash
cd "Universal Converter"
python3 app.py
```

Danach öffnen:

```text
http://127.0.0.1:5050
```

## Projektstruktur

```text
Universal Converter/
  app.py
  requirements.txt
Universal Converter starten.app/
Universal Converter schließen.app/
```

Der Ausgabeordner wird absichtlich von Git ignoriert:

```text
Universal Converter Export/
```

Logs und PID-Datei liegen bei App-Start per Doppelklick unter `~/Library/Logs/Universal Converter` und `~/Library/Application Support/Universal Converter`.

## Lizenz

MIT License. Siehe `LICENSE`.
