# Clipboard

Everything you copied today is one tap away, in a row above the keyboard. Copies you pin stay at the top, and what you copy on your laptop shows up on your phone, with no account to sign in to.

## Use case

You copy a link or an address on your laptop and want it on your phone a moment later, or you copied something this morning and want it back. Clipboard keeps your copies from the last 8 hours, shows the latest three in a row above the phone's keyboard, and keeps the ones you pin until you unpin them. It saves text and links only, never images, and it never saves a one-time code such as "Your code is 482913". Your phone and laptop pair with a short code, so there is no account.

## How it uses Relate

The laptop side keeps its data in Relate (the `relate-db` package, `import relate`), in an embedded directory store: `relate.connect(path)` opens a folder, with no database server.

- **Items:** each copy is a `Copy` item (its text, when it was copied, the device, whether it is pinned). Each device, the phone and the laptop, is a `Device` item.
- **Links:** `COPIED_ON` goes from a copy to the device it came from. `PINNED` goes from a copy to the pins, so which copies are pinned is a link, not only a flag.
- **Two saved queries:** today's copies, and copies from the laptop.
- **Mode:** the embedded directory store, one process on the laptop. The phone never opens the store; it asks the laptop's small web server for copies.

`store.py` is the only file that talks to Relate.

## Setup and run

Laptop side (Python 3.12 or newer):

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python clipboard.py
```

It prints a pairing code and the port (8791 by default; `--port 0` picks a free one). The phone sends the code with each request.

Phone side:

- The ready-made web build is in `dist/`. Serve that folder as static files at the root of a port (for example `python3 -m http.server 8080 --directory dist`) and open it in a phone-sized window, 393 x 852. No package download is needed.
- To work on the app: `npm install`, then `npm run web` for the web version, or `npx expo start` and Expo Go on a real phone.

Tests:

- The four demo tests: `python -m pytest -q demo-tests`
- The app's tests: `npm test`

## Where the data lives

The store is the directory `~/.clipboard-store` unless you pass another folder with `--store`. Delete the folder and the copies are gone; nothing is kept anywhere else.

## Parts

Each part of the product, and where it lives.

| Part | What it does | Files |
| --- | --- | --- |
| Keyboard row | Shows the latest copies above the keyboard; tap one to paste it. | `src/`, `App.tsx` (the app); `GET /row` in `clipboard.py` |
| Pins | Copies you pin stay at the top and are never cleared; search within pins. | `pins.py`, `search.py`, `clipboard.py` |
| Laptop link | What you copy on the laptop shows up on the phone, with no account. | `clipboard.py` (the laptop companion and its server), `src/` (the phone's side) |
| History | Where copies are kept, with when and where each was copied. | `store.py` |
| Groundwork | The project's setup. | `requirements.txt`, `package.json`, `app.json`, `conftest.py`, `demo-tests/` |

In the web build the keyboard row and the laptop link are stand-ins, labelled as such on screen. A web page cannot sit above a phone's keyboard or read a laptop's clipboard, so the row is drawn inside the page and a button plays the part of a copy arriving from the laptop. The real keyboard row needs a native keyboard extension on the phone, and the real laptop link needs `clipboard.py` running on the laptop.
