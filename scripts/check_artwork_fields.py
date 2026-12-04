"""Check artwork field clearing, then reset event 59 to its seeded state."""

import sys

sys.path.insert(0, "scripts")

import probe_admin_artwork as p

SEED = {
    "poster_url": "/event-images/nlng-golf-classic-2026.webp",
    "poster_credit": "Official NLNG Golf Classic 2026 event photograph (NLNG)",
    "flyer_is_official": "true",
    "verification_status": "verified",
}


def show(label, token):
    status, text, event = p.json_call("GET", "/events/59", token)
    print(label, "| credit=", repr(event["flyer_credit"]), "url=", event["poster_url"])
    return event


def put(fields, token):
    body, content_type = p.multipart(fields)
    status, text = p.call(
        "PUT", "/admin/events/59/artwork", token, body=body, content_type=content_type
    )
    print("PUT", fields, "->", status, text[:160])
    return status


def main():
    token = p.login()

    put(dict(SEED), token)
    show("after seed", token)

    put({"poster_credit": "temp credit"}, token)
    show("after set credit", token)

    put({"poster_credit": ""}, token)
    show("after empty credit", token)

    put({"poster_credit": " "}, token)
    show("after whitespace credit", token)

    put(dict(SEED), token)
    final = show("after final reset", token)

    assert final["flyer_credit"] == SEED["poster_credit"], final["flyer_credit"]
    assert final["poster_url"] == SEED["poster_url"]
    print("EVENT 59 RESTORED TO SEED")


if __name__ == "__main__":
    main()
