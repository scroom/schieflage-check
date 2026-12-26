"""Asks for the details of the imprint and stores them on this server.

    python3 deploy/ask_contact.py /etc/schieflage/contact.json
"""

import json
import sys
from pathlib import Path

QUESTIONS = {
    "name": "Vor- und Nachname",
    "street": "Strasse und Hausnummer",
    "city": "Postleitzahl und Ort",
    "email": "E-Mail-Adresse fuer die Website",
    "hosting": "Anbieter des Servers, mit Ort",
    "source_url": "Adresse des oeffentlichen Quelltexts (leer lassen, wenn es noch keine gibt)",
}


def ask(field, question):
    while True:
        answer = input(f"   {question}: ").strip()
        if field == "source_url" and (not answer or answer.startswith("https://")):
            return answer
        if field == "email" and "@" in answer or field not in ("email", "source_url") and answer:
            return answer
        print("   Bitte noch einmal.")


def main():
    # Umlauts must arrive correctly even if the terminal is set to plain ASCII
    sys.stdin.reconfigure(encoding="utf-8")
    answers = {field: ask(field, question) for field, question in QUESTIONS.items()}
    Path(sys.argv[1]).write_text(json.dumps(answers, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"   Stored in {sys.argv[1]}. Change it there at any time, then run: schieflage website")


if __name__ == "__main__":
    main()
