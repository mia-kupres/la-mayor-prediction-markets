# May 6 LA Mayor Debate

Prediction-market reaction across Kalshi and Polymarket

- Event: NBC4 and Telemundo 52 Los Angeles mayoral debate
- Time: Wednesday, May 6, 2026, 5:00-6:00 PM PDT
- Candidates: Karen Bass, Nithya Raman, Spencer Pratt

---

# Executive Takeaway

- Both platforms repriced Bass and Pratt upward after the debate.
- Both platforms repriced Raman sharply downward.
- The main signal is visible from +6h through +72h, not at +1h.
- This is market-reaction evidence, not a causal estimate.

---

# Event Anchor And Scope

| Field | Value |
| --- | --- |
| Event ID | `nbc4_telemundo_debate_2026_05_06` |
| Local time | Wednesday, May 6, 2026, 5:00-6:00 PM PDT |
| UTC anchor | 2026-05-07T00:00:00+00:00 |
| Candidates | Karen Bass, Nithya Raman, Spencer Pratt |
| Source | https://www.nbclosangeles.com/news/local/candidates-invited-for-nbc4-and-telemundo-52-california-gubernatorial-and-los-angeles-mayoral-debates-announced/3884578/ |

---

# Core Figure

![May 6 debate deep dive](assets/may_6_debate_deep_dive.png)

The shaded band is the scheduled debate hour; the dotted marker is +24h.

---

# Event-Window Moves

Price changes are probability-point moves relative to debate start.

| Candidate | Platform | Start | +1h | +6h | +24h | +72h |
| --- | --- | --- | --- | --- | --- | --- |
| Karen Bass | Kalshi | 29.5% | -3.5 pp | +19.0 pp | +18.5 pp | +19.0 pp |
| Karen Bass | Polymarket | 27.5% | -2.0 pp | +19.5 pp | +18.5 pp | +21.0 pp |
| Nithya Raman | Kalshi | 51.5% | +4.0 pp | -21.0 pp | -23.0 pp | -33.0 pp |
| Nithya Raman | Polymarket | 54.5% | 0.0 pp | -24.0 pp | -28.0 pp | -36.0 pp |
| Spencer Pratt | Kalshi | 16.5% | 0.0 pp | +5.5 pp | +8.0 pp | +12.5 pp |
| Spencer Pratt | Polymarket | 13.5% | +1.0 pp | +9.0 pp | +10.0 pp | +11.0 pp |

---

# Karen Bass

- Cleanest positive reaction case: a small one-hour dip followed by large gains on both platforms.
- Kalshi: 24h +18.5 pp, 72h +19.0 pp.
- Polymarket: 24h +18.5 pp, 72h +21.0 pp.
- Lead-lag: kalshi_leads, best lag 7m, correlation 0.1941.
- Debate-window gap: mean Kalshi-minus-Polymarket +2.8 pp; mean absolute gap 2.8 pp.

---

# Nithya Raman

- Cleanest negative reaction case: large declines on both platforms by +6h, +24h, and +72h.
- Kalshi: 24h -23.0 pp, 72h -33.0 pp.
- Polymarket: 24h -28.0 pp, 72h -36.0 pp.
- Lead-lag: kalshi_leads, best lag 8m, correlation 0.1402.
- Debate-window gap: mean Kalshi-minus-Polymarket -2.0 pp; mean absolute gap 2.3 pp.

---

# Spencer Pratt

- Positive repricing case, but less clean because the window overlaps separate campaign news.
- Kalshi: 24h +8.0 pp, 72h +12.5 pp.
- Polymarket: 24h +10.0 pp, 72h +11.0 pp.
- Lead-lag: kalshi_leads, best lag 5m, correlation 0.0321.
- Debate-window gap: mean Kalshi-minus-Polymarket +3.0 pp; mean absolute gap 3.0 pp.

---

# Timing And Platform Gaps

Lead-lag labels use the full May 1-12 window. Gap summaries use t-6h through t+24h around the debate.

| Candidate | Conclusion | Best lag | Best corr. | Reg. p-value |
| --- | --- | --- | --- | --- |
| Karen Bass | kalshi_leads | 7m | 0.1941 | 2.23e-124 |
| Nithya Raman | kalshi_leads | 8m | 0.1402 | 2.29e-69 |
| Spencer Pratt | kalshi_leads | 5m | 0.0321 | 5.61e-07 |

| Candidate | Mean gap | Mean abs. | Max abs. | First | Last |
| --- | --- | --- | --- | --- | --- |
| Karen Bass | +2.8 pp | 2.8 pp | 12.5 pp | +2.0 pp | +2.0 pp |
| Nithya Raman | -2.0 pp | 2.3 pp | 9.5 pp | -2.0 pp | +2.0 pp |
| Spencer Pratt | +3.0 pp | 3.0 pp | 6.0 pp | +4.0 pp | +1.0 pp |

---

# Limits And Next Work

- No causal estimate of the debate effect.
- Pratt overlaps the Guardian AI-ad report later that evening.
- Volume conclusions are not supported by the current event table.
- Current follow-up ends with the May 1-12 collection window.
- Next work: extend collection beyond May 12 and rerun the package.
