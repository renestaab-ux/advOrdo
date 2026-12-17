"""Posteingang: neue Dokumente aus überwachten Ordnern und aus dem E-Mail-Programm, mit Zuordnungsvorschlägen.

- ``speicher``: Einstellungen (überwachte Ordner, E-Mail-Ordner), Einträge und ihre Dateien in der Aktendatenbank
  der aktiven Arbeitsumgebung; Zuordnen zu einer Akte und Ablehnen.
- ``abruf``: Ordner und E-Mail-Programm nach Neuem durchsehen. Ordner werden nur gelesen; eine Datei wird erst
  verschoben, wenn das für den Ordner ausdrücklich eingestellt ist und sie einer Akte zugeordnet wurde.
- ``vorschlaege``: zu welcher Akte ein Eintrag passt (Aktenzeichen, Beteiligte, Absender) und welche Daten
  daraus zu erfassen sind (Fristen, Termine, gerichtliches Aktenzeichen), jeweils mit Fundstelle.

Nichts wird ohne Bestätigung einer Akte zugeordnet: Der Posteingang macht nur Vorschläge.
"""

from __future__ import annotations

import sqlite3

from . import speicher


def einrichten(con: sqlite3.Connection) -> None:
    speicher.einrichten(con)
