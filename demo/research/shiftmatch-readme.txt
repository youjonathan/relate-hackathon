Made up for the saved example; not a real page.
Shift Match (the example team's project; this page is made up for the saved example)

## Use case
A food bank fills its volunteer shifts by text message. A volunteer gets a text about an open shift and replies YES to take it; organizers see who is coming on a dashboard.

## How it uses Relate
Mode: directory. Shifts and volunteers are items in one Relate directory store, and a sign-up is a link between a volunteer and a shift, so "who is coming on Saturday" is one query.

## Setup and run
1. Install the requirements: pip install -r requirements.txt
2. Start the text gateway in test mode: python -m shiftmatch.gateway --test
3. Open the dashboard: python -m shiftmatch.dashboard

## Where the data lives
The store is the directory data/shiftmatch.graph, made on the first run and kept out of git.
