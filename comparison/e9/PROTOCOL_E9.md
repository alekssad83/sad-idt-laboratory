# Protocol E9: a forecast of the number of earthquakes in the first quarter of 2027

Written 2026-12-23, before the catalogue was downloaded or fitted. Author: Claude (AI), for Aleksei Sadovnikov. Program: Laboratory 1.0, code unchanged (commit 52862fe).

**What is forecast:** how many earthquakes of each magnitude class the world will have from 2027-01-01 00:00 to 2027-04-01 00:00 UTC. **Not** where, when or whether a particular earthquake will happen. The forecast has no use for safety decisions.

**Why Laboratory:** the number of earthquakes falls exponentially with magnitude (Gutenberg-Richter law, log10 N = a - b M). Counts per class are exactly the model of Laboratory with t = magnitude, and b = lambda / ln 10. Fitting a straight line to log counts is a known error (Marzocchi and Sandri 2007, doi:10.4401/ag-4422).

**Known beforehand.** Published yearly numbers in news and USGS pages: about 15 earthquakes of magnitude 7 and one of 8 or more per year, on average 133 of magnitude 6 or more in 2016-2025, 91 until mid-August 2026; b is close to 1 worldwide. The scripts were tested on invented catalogues only.

## Data

USGS ComCat, event type "earthquake", magnitude 4.95 and more, 2006-01-01 to 2026-10-01, fetched year by year. Magnitudes are rounded to one decimal (halves up). The preferred magnitude of the catalogue is used, although its type varies. Files and SHA-256 are kept.

## Forecast

1. Count 2006-2025 in classes of 0.5 from 5.5 (5.5-5.9, 6.0-6.4, ... 9.0-9.4). Laboratory gives lambda. A second fit starts at 5.0; it is reported, but not used for the forecast.
2. Lambda gives the share of each class. Classes from 8.0 are joined.
3. The total of a quarter varies more than chance alone, because of aftershocks. So the total is drawn from the 80 quarters of 2006-2025, scaled to 90 days, then divided by the shares (100000 repetitions, seed 20270101). The result is a median and a 95 % band for each of six classes and for all of 6.0 and more.
4. Check on the past: the same bands are compared with the quarters 1 to 3 of 2026, which were not used for the fit. These quarters are over, so this is not a forecast.

## Final check, fixed now

On or after 2027-04-15 the catalogue for the first quarter of 2027 is fetched once with the same rules, and `e9/quake.py check` compares it with the stored `PREDICTION.json`. Later catalogue revisions are ignored. The result is published whatever it is. For comparison the plain average of the 80 quarters is shown, a forecast that needs no fit.

## Expectations

| | Expected |
|---|---|
| H9.1 | Laboratory answers for both fits |
| H9.2 | b for 5.5 and more is between 0.90 and 1.15 |
| H9.3 | A straight line through the logarithms gives a b that differs by more than two standard errors |
| H9.4 | Past quarters of 2026: at least 16 of 18 classes inside the bands |
| H9.5 | First quarter of 2027: at least 5 of 6 classes inside the bands |
| H9.6 | First quarter of 2027: the number of all earthquakes of 6.0 and more is inside its band |

One run; a rerun only for a failure of a service or an error in a script, with the reason recorded.
