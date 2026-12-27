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

**Library mapping**:
Which of the **main server's** libraries an **other server's** library gets its cards from. The two can have different names. A library mapped to **any library** gets cards from whichever has the show.
_Avoid_: Library link, pairing, sync rule

**Make main**:
To swap an **other server** with the **main server**. The old main server becomes an other server, and stays connected.
_Avoid_: Change server, replace, promote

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

**Laid out**:
A show where at least one episode has a card: **FrameTxt's card**, or the **artist's card** where the **main server** is **showing** it. It can still have episodes with no card.
_Avoid_: Done, complete

**Covered**:
An episode whose **main server** is **showing** the **artist's card**, where nobody **picked** or worked on **FrameTxt's card**. What an **other server** is showing doesn't change it.
_Avoid_: Artist episode, taken over

**Pick a still**:
The mark on a card when no TMDB still has room for its text where the show puts it, without covering a face. Someone chooses another still, or moves the text.
_Avoid_: Needs still, still missing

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

### Signing in

**Owner**:
The one person a FrameTxt belongs to, and the only one who can sign in to it. There is one owner account, however many ways there are to sign in to it.
_Avoid_: User, admin, member

**Sign-in provider**:
The outside service that vouches for the **owner**, so they can sign in without FrameTxt's password.
_Avoid_: Identity provider, IdP, SSO server

**Linked identity**:
The one account at the **sign-in provider** that opens the **owner** account. Any other account there is refused.
_Avoid_: Connected user, OIDC user, external account

**Attempt**:
One trip to the **sign-in provider** and back. It works once, for ten minutes, in the browser that started it.
_Avoid_: Flow, handshake, login request
