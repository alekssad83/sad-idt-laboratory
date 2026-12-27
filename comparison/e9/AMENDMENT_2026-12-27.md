# Amendment to protocol E9, 2026-12-27

Written before the forecast period began. [PROTOCOL_E9.md](PROTOCOL_E9.md) and `PREDICTION.json` are not changed. ChatGPT found these points in its checks of the release candidates (tasks 011 to 013).

## 1. The final check

The protocol names `quake.py check`. That command fetched the catalogue, calculated and stored in one go, and it replaced its files when it was run again. It is switched off. `check_e9.py` takes its place. It only reads and prints: it does not use the network and writes no file.

What stays the same: the query, the period, each event once, rounding, classes, bands and the first possible day (15 April 2027).

The steps, fixed now:

1. On or after 15 April 2027 two files are fetched in the same minutes, the table and the number of events that USGS gives for the same query:

   ```
   curl -fo 2027Q1.csv "https://earthquake.usgs.gov/fdsnws/event/1/query?format=csv&eventtype=earthquake&minmagnitude=4.95&orderby=time-asc&starttime=2027-01-01&endtime=2027-04-01"
   curl -fo 2027Q1_count.txt "https://earthquake.usgs.gov/fdsnws/event/1/count?eventtype=earthquake&minmagnitude=4.95&starttime=2027-01-01&endtime=2027-04-01"
   ```

2. Both files are committed and pushed, so that everybody can see them in the public repository, **before** `check_e9.py` is run.
3. `python3 check_e9.py 2027Q1.csv 2027Q1_count.txt`. The result is published whatever it is.
4. The first pair of files that the program accepts counts. Later revisions of the catalogue are ignored.
5. A pair is refused when the number of rows is not the number that USGS gives, or when a row is not whole, repeats an event, is out of order, or has a time, magnitude or type that does not belong to the query. The program then prints the reason and no result. Both files are fetched again under new names, and the refused files stay in the repository.
6. If an error is found in the program itself, the first files and the first result stay published, and the correction is shown beside them with the reason.

What this proves and what not:

- Anybody can repeat the calculation from the published files.
- Equal numbers of rows make a cut-off table very unlikely to pass. They do not prove that both answers of USGS come from the same state of the catalogue, or that the files come from USGS. Anybody can fetch the table again and compare; later revisions by USGS will cause some differences.
- The public history shows the order of the steps only as long as it is not rewritten. Whoever wants to be sure can keep a copy of the files on the day they appear.
- It cannot be shown that nobody looked at the catalogue earlier, because it is public. The bands were published before the period began, so looking earlier could not change them.

## 2. Two details of the simulation that the protocol does not mention

They were in `quake.py` when the forecast was made:

- Lambda is not fixed. In each of the 100000 repetitions it is drawn from a normal distribution with the value of Laboratory as mean and its standard error (0.0254) as spread.
- The total of a quarter, scaled to 90 days, is rounded to a whole number before it is divided among the classes.

With a fixed lambda ChatGPT got the same bands for the six classes and 21-61 instead of 22-61 for all of 6.0 and more.

## 3. What the bands mean

Each band is a 95 % band for one class. It does not follow that all six hold together with 95 %. The standard errors hold only if the model holds.
