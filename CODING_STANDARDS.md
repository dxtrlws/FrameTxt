# What a review looks for

For whoever reviews a change. These need judgement; `scripts/check.sh` checks everything a machine can. The project's rules are in `CLAUDE.md` and the `docs/dev/` page for the area.

## Read it as an attacker

FrameTxt has one owner and holds keys to their media servers. The attacker to have in mind is a **guest at home**: "Skip sign-in at home" lets them in, so they are signed in, can call every route, and don't know the password. A browser left open is the same. For each route and setting the change touches, ask what the guest gains:

- **Can a saved key leave?** Not only in an answer: also by pointing a saved key at an address the guest controls, through a form, a Test button, an imported file, or an odd value (not text, a stray space, a user name in the address).
- **Can they get past the password?** By replacing what it protects (a backup, a settings file, starting over), or by turning off what asks for it.
- **What can they do with two requests at once?** Anything checked, then used after a wait (another server, a slow upload) may have changed in between.
- **What does a stranger reach?** Routes in `main.OPEN` answer people who aren't signed in: what do they learn, and how much work or memory can they use up?
- **What ends up in the log, History or an error?** Follow the value into the libraries it's handed to: some log their input. Bug reports carry the log.

## Read each fix as a new change

A fix for a hole is where the next bug is. Ask:

- What worked before that this now refuses? Try the same value written another way: a trailing slash, capitals, a default port, `Name <address>`.
- Does it hold for every way to reach the bug, not only the one reported: the form, the import, the test button, the background task?
- Would its test fail without the fix?

## Ask what happens when it can't tell

When something can't be read or reached, does the code keep that apart from "looked, and found nothing", and does it look again later? Follow the answer to where it's saved, cached or marked as checked.

## Ask each criterion for its proof

Go through the acceptance criteria of the issue and its parent, and the tests the spec asks for. For each, name the test that would fail without it, or the check someone did by hand and what they saw. One without either is a finding, however right the code looks. So is one you couldn't verify: list it, and it's settled before the change is called ready.

## Text people read

Short, plain English. It says what happened and what to do, in the words of `GLOSSARY.md`.
