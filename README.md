# TravelAgent
- **Problem:** Trip planning and reference lookups can be difficult when connectivity is unreliable.
- **Architecture:** A local Python service combines a local model, Kiwix archives, and bundled map data; setup and downloaded resources are required.
- **Verified scope:** The [local service](travelagent.py) supports 2 offline reference sources, Wikipedia and Wikivoyage; coverage depends on the archives installed.

An offline travel planner. Describe a place, trail or region; a small language model running on your own computer suggests ideas and a route, checks each stop against Wikivoyage and Wikipedia, and shows the stops on maps you can print. Nothing is sent to an online service. User Guide and tips are included in HELP.

**Status: v0.62.** Checked by an automated test pack; I have run real trips on it up to v0.57. Windows 11 is the only system it has been used on; macOS and Linux are untested. Please report problems as GitHub issues.

**Licence:** [PolyForm Noncommercial 1.0.0](LICENSE). Free for noncommercial use. This is source-available, not open source. Credits and data terms are in [NOTICE.md](NOTICE.md).

## What runs, and on which port

Three programs run on your own computer. TravelAgent starts the other two for you if you give it their start commands in Setup.

| Port | Program | What it does | Where to change it |
|---|---|---|---|
| **8765** | TravelAgent (`travelagent.py`) | Serves the page you use at http://127.0.0.1:8765. Listens on this computer only. | Setup, "TravelAgent port", or `TA_PORT` |
| **8080** | Model server: `llama-server` from [llama.cpp](https://github.com/ggml-org/llama.cpp) | Runs the language model. TravelAgent talks to it with the OpenAI-style `/v1/chat/completions` and `/v1/models`. The default model name is `local-main` (set it with `--alias local-main`). | Setup, "Model server address", or `TA_LLM` |
| **8091** | Wikipedia and Wikivoyage: `kiwix-serve` from [Kiwix](https://www.kiwix.org) | Serves the two offline wikis that stops are checked against. | Setup, "Kiwix address", or `TA_KIWIX` |

**Changing a port.** Setup has a row for each of the three.
- **Model server (8080) and Kiwix (8091):** change the address, press Test, then Save. If TravelAgent starts Kiwix for you, it uses the port in the Kiwix address. If it starts the model server for you, put the same port after `--port` in the start command.
- **TravelAgent itself (8765):** the last row, "TravelAgent port". A new number takes effect the next time TravelAgent starts, and Save shows the address to open. You can also set the `TA_PORT` environment variable, which wins over the row, or put `"port": "9000"` in `settings.json`.
- The three ports must all be different, and TravelAgent's own must be from 1024 to 65535.

If another program already uses a port, a message box says so and the same text is in `data/helper.log`.

## What you need to download

1. **Python 3.12.** Standard library only: there is nothing to `pip install`.
2. **A browser.** I used Microsoft Edge.
3. **llama.cpp.** Get `llama-server` from the llama.cpp releases page. Any model it can load will start; I used Gemma 3 4B as a GGUF file. Other servers that answer `/v1/models` (LM Studio, Ollama) are untested.
4. **Kiwix.** Get `kiwix-serve` from [Kiwix tools](https://www.kiwix.org/en/applications/), then two `.zim` files from the [Kiwix library](https://library.kiwix.org): **English Wikipedia** (the "nopic" file is smaller) and **English Wikivoyage** (the "maxi" file). Put both in one folder.
5. **Maps (all optional).** See the next section.

## Start

1. Download this repository and unzip it. Keep all the files together in one folder.
2. Start it: double-click `TravelAgent.pyw` (no console window), or run `python travelagent.py`. Your browser opens.
3. The first time, **Setup** opens by itself. Fill in the rows, press **Test** on each, then **Save**:
   - **Model server: start command** (optional). For example: `"C:\Tools\llama-server.exe" -m "C:\Models\model.gguf" --port 8080 --alias local-main`
   - **Model server address**: `http://127.0.0.1:8080`
   - **Kiwix program**: the path to `kiwix-serve`
   - **Kiwix address**: `http://127.0.0.1:8091`
   - **Folder of Kiwix .zim files**, then pick the **Wikipedia file** and the **Wikivoyage file**
   - **Saved trips folder**
   - the map folders, if you have them
4. If you leave the two start commands empty, start `llama-server` and `kiwix-serve` yourself on ports 8080 and 8091 before you open TravelAgent. TravelAgent stops only the programs it started itself when you press **Quit**.

Settings are kept in `settings.json`, map calibrations and logs in `data/`, trips in your trips folder. An update never replaces them.

## Maps

Screen 3 always has the **Outline Map**, drawn from the shipped Natural Earth files. It needs no setup. The other maps come from folders you choose in Setup. None of them are included.

| Setup row | What goes in it | File names |
|---|---|---|
| Country maps folder | Country maps, for example the CIA World Factbook maps (public domain) | `albania--Transportation.jpg`, `benin_admin.jpg` (country, then type). Files named any other way are listed in Settings, where you say what each is. |
| Illustrated maps folder | Illustrated city or country maps | Names like `illustrated-paris-tourist-map-1000x1000.png`. Any other image is listed in Settings with a guess and a Use button. |
| State and province maps folder | One map per state or province | `us--washington.jpg`, `ca--british-columbia.jpg` |

A picture map shows no pins until you calibrate it once: click at least two clearly labelled places and type their names. The calibration is saved in `data/`.

## Shipped data files

These are in the repository and must stay beside `travelagent.py`: `worldmap.json`, `worldmap_detail.json`, `worldmap_regions.json`, `cities.json`, `airports.json`. They give you the Outline Map, state and province lines, and a city list for placing stops, with no setup. The airport and state files are optional; without them stops are not marked with an airport * and state lines are not drawn.

## Environment variables

An environment variable wins over Setup (Setup says so on that row). The main ones: `TA_PORT`, `TA_LLM`, `TA_MODEL`, `TA_KIWIX`, `TA_TRIPS`, `TA_MAPS`, `TA_CITYMAPS`, `TA_REGIONMAPS`, `TA_SETTINGS`, `TA_DATA`, `TA_VOYAGE` and `TA_WIKI` (the book names inside Kiwix).

## Online links

TravelAgent is a local app: it runs on your computer and is not a web app you install from a website. Everything above works without internet once downloaded. The only things that need internet are plain links that open in a new browser tab: Rome2Rio and Google Maps (for exact routes and places) and the two companion apps below. TravelAgent itself sends nothing to them.

## Online links

TravelAgent is a local app: it runs on your computer and is not a web app you install from a website. Everything above works without internet once downloaded. The only things that need internet are plain links that open in a new browser tab: Rome2Rio and Google Maps (for exact routes and places) and the two companion apps below. TravelAgent itself sends nothing to them.

## Before you go: TravelPrep and VisaBrowser

Two companion web apps cover what a planner cannot check offline:

- [TravelPrep](https://kchorst.github.io/Travel-Prep/): country profiles and travel-preparation guidance for 196 destinations.
- [VisaBrowser](https://kchorst.github.io/VisaBrowser/): tourist entry requirements for one traveller or a group with different passports.

These two apps are separate from TravelAgent and are not built into it. The map screen has a "Before you go" panel with, for each country on your trip, a link to each, which opens the hosted page in a new browser tab. Only the two-letter country code is in the link; TravelAgent sends no trip details. Check current entry rules with official sources before you travel.

## More

[docs/USER_GUIDE_AND_CHANGELOG.txt](docs/USER_GUIDE_AND_CHANGELOG.txt) has the full user guide and the change log from v0.50 to v0.62.
