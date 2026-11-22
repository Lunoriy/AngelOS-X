# AngelOS! – Startsound

Mitgeliefert ist `start.oga` (Ogg Vorbis, 3,4 s): ein weicher, abklingender
Akkord mit leichtem Stereo-Raum, erzeugt von `tools/make-media.py`.

Der Startsound ist standardmäßig ausgeschaltet:

```bash
angel boot sound on     # beim Sitzungsstart abspielen
angel boot sound off    # wieder abschalten
angel boot sound        # aktuellen Zustand anzeigen
```

`angel-session` ruft `angelboot sound` auf; abgespielt wird über `pw-play`,
`paplay` oder `aplay` (PipeWire ist im Live-System enthalten). Die Datei lässt
sich in `/etc/angelos/boot.conf` über `STARTSOUND_FILE` ersetzen.
