# FrameTxt

FrameTxt puts designed episode-title cards on the episodes of a media server, and lives alongside the cards artists make. These are the words for whose card is where.

## Language

### Servers

**Main server**:
The one media server FrameTxt reads its library from. It decides whether an episode is **covered**.
_Avoid_: Primary, Plex (when any server is meant)

**Other server**:
A media server besides the **main server** that also gets FrameTxt's cards.
_Avoid_: Extra server, secondary, backup server

### Cards

**FrameTxt's card**:
The episode picture FrameTxt made, with the title typed on a real still.
_Avoid_: Our card, generated card

**Artist's card**:
An episode title card made by a person and saved in AURA. Being saved there doesn't mean a server shows it.
_Avoid_: AURA card, MediUX card, custom card

**Showing**:
What one server really displays for an episode now. It is a fact about each server on its own, so two servers can be showing different cards.
_Avoid_: Synced, applied

**Covered**:
An episode whose **main server** is **showing** the **artist's card**, where nobody **picked** or worked on **FrameTxt's card**. What an **other server** is showing doesn't change it.
_Avoid_: Artist episode, taken over

**Changed there**:
A server that was sent **FrameTxt's card** and is now **showing** a picture that is neither that card nor the **artist's card**.
_Avoid_: Out of sync, overwritten

**Keeping theirs**:
Someone's choice to leave an **other server's** picture as it is, whatever it is.
_Avoid_: Ignored, skipped

**Picked**:
Someone's choice of **FrameTxt's card** over the **artist's card** for an episode. It is one choice for the episode, on every server. It lasts until the **main server** is **showing** the **artist's card** again, and then it has to be made again.
_Avoid_: Own card, override

**To pick**:
An episode in Review whose **main server** is **showing** the **artist's card**, waiting for someone to choose between that and **FrameTxt's card**. Working on FrameTxt's card isn't choosing it.
_Avoid_: Conflict, changed

**Original**:
The picture a server was **showing** right before **FrameTxt's card** went there, which Restore brings back. It can be an **artist's card**.
_Avoid_: Backup, default picture
