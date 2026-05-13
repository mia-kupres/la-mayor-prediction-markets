# May 6 Debate Presentation Package

This folder contains presentation-ready exports derived from `codex_docs/MAY_6_DEBATE_REPORT_2026-05-13.md` and the generated clean analysis artifacts.

## Files

- `index.html`: browser and print-ready slide deck.
- `may_6_debate_deck.md`: Markdown slide deck with `---` slide separators.
- `speaker_notes.md`: speaker notes keyed to the deck.
- `one_page_brief.md`: one-page handout version.
- `manifest.json`: source and output manifest.
- `assets/may_6_debate_deep_dive.png`: local copy of the debate figure.

## Regenerate

```bash
python -m src.analysis.debate_report_package
```

The full project workflow also regenerates this package through `make analyze` and `make reproduce`.

## Source Event

- Event ID: `nbc4_telemundo_debate_2026_05_06`
- Event: NBC4 and Telemundo 52 Los Angeles mayoral debate
- Debate start: Wednesday, May 6, 2026, 5:00 PM PDT
- Source: https://www.nbclosangeles.com/news/local/candidates-invited-for-nbc4-and-telemundo-52-california-gubernatorial-and-los-angeles-mayoral-debates-announced/3884578/
