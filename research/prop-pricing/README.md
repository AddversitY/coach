# Prop pricing

`tools/prop_pricing.py` makes player props a first-class price comparison.
It is a comparison, not a pick.

- **When:** one hour before each kickoff, from the newest prices saved at or
  before that moment (books more than 3 hours behind are left out).
- **Fair chance:** each book's margin is removed from its own Over and Under.
  A book on another line is moved onto the line with the curves in
  `tools/prop_crossline.py`, or left out. At least 2 books are needed.
  Anytime touchdown is one-sided, so it stays unavailable.
- **Logged:** every saved price that pays more than a fair payout at that
  chance, with the chance between 10% and 90%. The first price is kept.
- **Scored:** after kickoff, against the closing consensus built the same way
  from prices saved within 3 hours of kickoff. A missing close is unavailable.
- **Scorecard:** one row per prop at the line most books posted goes into
  `assets/accuracy-scorecard.json` as a priced prop once the box score is in
  `assets/nfl-player-stats.json`. Coach's chance there is the pre-kickoff
  consensus; the book's is the closing consensus.
- **Gate:** `research/feature-registry.json` → `signals.prop-pricing` stays
  rejected until 200 scored comparisons beat the close with the low end of
  the 90% range above zero. The backtest below is evidence only.

`propline-backtest.json` runs the same rule on the free PropLine sample
(CC BY 4.0, Sep 18 to 29, 2026). That sample has only open and close prices,
so it is an opening-price test. Rebuild it with:

    python tools/prop_pricing.py --backtest nfl_graded_props_14d.csv.gz
