<!-- stand-in words (picks page): this whole file is what the reviewing helper hears; the first comment line is not sent -->
Job: keep
{{note_line}}
Time in the video: {{at}}

A team watched their demo video and wrote the note above. Decide whether it is a general rule for any demo video the team makes, or only a one-off fix for this moment of this cut.

Your working folder holds only note.txt (the note again, with its time) and rules.txt (the team's rules now, one line each: id, the kind of evidence, the rule). Read them with the Read tool; you have no other tool and no way to reach the internet.

- If the note says something that should hold for every moment of every cut, it is a rule. Write the rule in one plain line that any team could follow, and choose how it would be checked: frames (judged on pictures of the video), transcript (judged on the spoken words), timing (judged on when things appear and for how long) or eye (only a person can judge it).
- If it only fixes one spot, or repeats a rule already in rules.txt, it is not a new rule.
- Never choose a check that is a program's own measurement; a program is not one of the choices.

Finish your answer with one last line of JSON, and nothing after it:
{"keep": true or false, "words": "<the rule in one line, or empty when not kept>", "why": "<one plain line on why it matters, or empty>", "check": "frames" or "transcript" or "timing" or "eye"}
