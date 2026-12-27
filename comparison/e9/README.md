# E9. A forecast: how many earthquakes in the first quarter of 2027?

Made on 2026-12-23, published before 1 January 2027, to be checked on or after 15 April 2027. The result will be published whatever it is.

**This is not a prediction of where or when an earthquake will happen. It must not be used for any safety decision.** It says only how many earthquakes of each size the whole world is likely to have, as in earlier years.

| Magnitude | Middle value | 95 % band | Plain average of 2006-2025 |
|---|---|---|---|
| 5.5-5.9 | 79 | 54-133 | 84.4 |
| 6.0-6.4 | 25 | 14-44 | 25.4 |
| 6.5-6.9 | 7 | 2-16 | 7.6 |
| 7.0-7.4 | 2 | 0-6 | 2.4 |
| 7.5-7.9 | 1 | 0-3 | 1.0 |
| 8.0 and more | 0 | 0-2 | 0.3 |
| all of 6.0 and more | 35 | 22-61 | 36.7 |

Chance of at least one earthquake of 8.0 or more: 28 %. Period: 2027-01-01 00:00 to 2027-04-01 00:00 UTC.

## How it was made

The number of earthquakes falls exponentially with magnitude (Gutenberg-Richter law). That is the model of Laboratory, with magnitude in place of time. Laboratory 1.0.0 calculated the rate from 9827 earthquakes of magnitude 5.5 and more in 2006-2025: lambda = 2.366372, which is b = 1.028 ± 0.011. The bands come from a simulation with the 80 quarters of those years. The rules were written before the catalogue was downloaded: [PROTOCOL_E9.md](PROTOCOL_E9.md). Later additions, among them the steps of the final check and two details of the simulation: [AMENDMENT_2026-12-27.md](AMENDMENT_2026-12-27.md).

## What is known so far

| | Expected | Outcome |
|---|---|---|
| H9.1 | Laboratory answers for both fits | Yes |
| H9.2 | b between 0.90 and 1.15 | Yes. 1.028 |
| H9.3 | A straight line through logarithms differs by more than two standard errors | Yes. 6.1 |
| H9.4 | Past quarters of 2026: at least 16 of 18 classes inside the bands | Yes. 18 of 18 |
| H9.5 | First quarter of 2027: at least 5 of 6 classes inside | open until April 2027 |
| H9.6 | First quarter of 2027: the number of 6.0 and more inside its band | open until April 2027 |

## Limits

- The bands are wide, and the plain average is almost the same forecast. Success would show that the method works, not that something new was discovered.
- The law fits only roughly: chi2/(n-2) is 2.07 from magnitude 5.5 and 17.1 from 5.0. The second fit was not used, as fixed beforehand.
- The three quarters of 2026 were already over when they were compared, so H9.4 is a check on the past and not a forecast.
- The catalogue is revised later. The numbers belong to the day of the download.
- The forecast was made in a private repository of the author. For outsiders its date is the date of this publication.

## Files

- [PREDICTION.json](../../results/e9-2026-12-23/PREDICTION.json): the forecast, unchanged since it was made. SHA-256 `cb870d49d5e8bf19199190d4c6fc88a1038c31d6ebf79132273e8f77514fb68d`
- `QUARTERS.tsv`: number of earthquakes per class and quarter, 2006 to September 2026
- `results/e9-2026-12-23/`: full output, the two job files for Laboratory, and the SHA-256 of the downloaded catalogue files
- `quake.py`: the program that made the forecast (Python with numpy). Its forecast part is unchanged.
- `check_e9.py`: the program for the final check (Python only). It only reads and prints. The steps for April 2027 are in the [amendment](AMENDMENT_2026-12-27.md).

On 2026-12-27 lambda and the bands were calculated again with separate code: lambda from 5.5 agreed to 16 digits, and the bands to within one earthquake. ChatGPT also recalculated them on the same day and confirmed them.

## Source

U.S. Geological Survey (2017). Advanced National Seismic System (ANSS) Comprehensive Catalog. [doi:10.5066/F7MS3QZH](https://doi.org/10.5066/F7MS3QZH). Downloaded on 2026-12-23. The catalogue itself is not copied here. The protocol, the program and this text were written by an AI system (Claude).
