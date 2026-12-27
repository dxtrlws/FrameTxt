"""Adding another server the way Settings does: sign in, see its libraries, then add it."""


def add_server(client, path: str, body: dict, libraries: list[dict] | None = None):
    """`libraries`: what's chosen for each, as the edit form sends it. Without it every one gets cards from any library."""
    held = client.post(path, json={**body, "extra": True})
    if held.status_code != 200:
        return held
    return client.post(f"/api/servers/adding/{held.json()['adding']}", json={"libraries": libraries or []})
