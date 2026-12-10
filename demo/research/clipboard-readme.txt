Made up for the saved example; not a real page.
Clipboard (the example team's project; this page is made up for the saved example)

## Use case
You paste earlier copies from the keyboard, not from an app. Everything you copied today is one tap away, in a row above the keyboard; copies you pin stay at the top, and what you copy on your laptop shows up on your phone, with no account to sign in to.

## How it uses Relate
Mode: directory. Copies and devices are items in one Relate directory store on the laptop, and a link says where each copy came from and which are pinned, so "what did I copy on the laptop today" is one query.

## Setup and run
1. Install the requirements: pip install -r requirements.txt
2. Start the laptop service in test mode: python -m clipboard.service --test
3. Open the menu-bar list: python -m clipboard.menubar

## Where the data lives
The store is the directory data/clipboard.graph, made on the first run and kept out of git.
