# Contributing

Thank you for helping. Bharat-MHEWS is a student demo, **not an official warning service**. If you are in danger, call 112. Do not use an issue to report an emergency.

To suggest something or report a mistake, [open an issue](https://github.com/shaleenchauhan18/BHARAT-MHEWS/issues/new/choose). Corrections to the Hindi, Tamil, Bengali and Assamese text are especially welcome, because all of it is a draft and needs review by fluent speakers.

## Set up

You need Python 3.12 or later. There is no build step for the pages.

On Windows, in PowerShell:

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000 --reload
```

On macOS or Linux:

```bash
python3 -m venv venv
venv/bin/python -m pip install -r requirements-dev.txt
venv/bin/python -m uvicorn backend.main:app --port 8000 --reload
```

Then open <http://127.0.0.1:8000>.

## Where things are

| Folder | What it holds |
|---|---|
| `backend/` | The API, scoring, alerts and saved data |
| `frontend/` | The pages, in plain JavaScript and CSS |
| `scripts/` | Tools that download data and train the models |
| `tests/` | The tests |

The [README](README.md#architecture) shows how they fit together.

## Run the tests

```powershell
.\venv\Scripts\python.exe -m pytest tests -q
```

They need no network and leave your data alone. To run one file, name it, for example `tests/test_hazards.py`. GitHub runs all of them on every pull request.

## Change text on the site

Every sentence on the site has a Hindi version in `frontend/hi.json`. The key is the exact English sentence:

```json
"All {0} places are at normal risk": "सभी {0} स्थानों पर खतरा सामान्य है"
```

- In `index.html`, write the English as normal. The page looks up the Hindi.
- In JavaScript, use `t("...")` for fixed text and `` tr`...` `` when it contains values.
- `{0}`, `{1}` and so on stand for those values. Keep all of them in the Hindi. Their order can change.
- If you change an English sentence, change its key too. If you remove one, remove its entry.
- Add `data-keep` to an element that should stay the same in both languages.

`tests/test_translations.py` fails if a translation is missing or no longer used.

The SMS messages are separate. They are in `backend/data/messages.json`, in five languages.

## Add a page file

List any new file in `frontend/` under `PAGES` in `frontend/sw.js`, or it will not work offline. `tests/test_offline.py` checks this.

## Rules for changes

- **Be honest about the data.** Sample, past and imaginary values must always be labelled.
- **Do not make the models sound better than they are.** Take results from `backend/data/hazard_models.json`.
- **Give a source for safety advice.** Use an official one, such as NDMA or IMD.
- **Do not weaken a test to make it pass.**
- **Never commit** access codes, databases, uploaded photos or downloaded training data.

## Send a pull request

1. Create a branch and make one change.
2. Add or update a test if the behaviour changed.
3. Run all the tests.
4. Open a pull request that says what changed and why. Add a screenshot if it changes how a page looks.
