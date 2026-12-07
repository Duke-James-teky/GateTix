"""Seed GateTix with curated, sourced external event listings.

These are third-party events that GateTix helps people discover. They are
marked ``is_external`` and always link to the organiser's own page; GateTix
does not issue tickets or passes for them.

Run from the backend folder:

    venv/Scripts/python.exe -m scripts.seed_curated_events

The script is idempotent: each listing owns a stable ``curated:`` occurrence
key, so re-running it updates the same rows instead of duplicating them.
Every date/time is stored in Africa/Lagos (WAT, UTC+01:00). Entries whose
schedule or price could not be confirmed from a primary/organiser source are
marked ``needs_verification`` for the admin team.
"""

from __future__ import annotations

from datetime import datetime, timezone
import secrets

from sqlalchemy import select

from app.core.security import hash_password
from app.database.session import SessionLocal
from app.models.enums import EventStatus, UserRole
from app.models.event import Event
from app.models.user import User

VERIFIED_AT = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)

EDITORIAL = {
    "name": "GateTix Editorial",
    "email": "editorial@gatetix.app",
}

CATALOGUE = [
    # ------------------------------------------------------------ Bonny Island
    {
        "key": "discover-bonny-fiesta-2026",
        "title": "Discover Bonny Fiesta 2026",
        "category": "music",
        "venue": "Bonny Island (main meeting point: St Stephen's Seaside)",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-13T00:00:00+01:00",
        "end": "2026-12-22T23:59:00+01:00",
        "source": "Discover Bonny",
        "url": "https://discoverbonny.com/discover-bonny-fiesta-2026",
        "source_url": "https://discoverbonny.com/discover-bonny-fiesta-2026",
        "verified": True,
        "verified_at": "2026-12-07T06:00:00+00:00",
        "time_tbc": True,
        "price_note": "Free entry · managed packages from NGN 37,000",
        "poster": "https://res.cloudinary.com/b9m6glxq/image/upload/v1794913038/discoverbonny/admin-uploads/images/poster_landscape.png-1794913037.webp",
        "official": True,
        "credit": "Official Discover Bonny Fiesta 2026 poster (Discover Bonny)",
        "gallery": [
            "https://res.cloudinary.com/b9m6glxq/image/upload/v1793971017/discoverbonny/gallery/discover_bonny.jpeg-1793971017.jpg"
        ],
        "description": (
            "Discover Bonny Fiesta 2026 is a ten-day island celebration running from "
            "13–22 December. The official programme highlights music and culture, island "
            "adventures, food and community experiences. The organiser says detailed "
            "programme times and some meeting points will be announced; optional managed "
            "packages are listed from NGN 37,000; free entry is also available. Check the official " 
            "event page for current package availability before making travel plans."
        ),
    },
    {
        "key": "bonny-island-marathon-2026",
        "title": "Bonny Island Marathon 2026",
        "category": "sports",
        "venue": "Bonny–Bodo Road (finish: Government Girls Secondary School)",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-19T06:00:00+01:00",
        "end": "2026-12-19T17:00:00+01:00",
        "source": "Bonny Island Marathon",
        "url": "https://www.bonnyislandmarathon.com.ng/bim/register",
        "source_url": "https://discoverbonny.com/events/bonny-island-marathon-2026",
        "verified": True,
        "verified_at": "2026-12-07T06:00:00+00:00",
        "price_note": "Free registration",
        "poster": "https://www.bonnyislandmarathon.com.ng/_next/image?url=%2Fimages%2F2026%2FMASTER_BRAND_HERO_rwrbim_s.jpg&w=3840&q=75",
        "official": True,
        "credit": "Official Bonny Island Marathon 2026 artwork (Bonny Island Marathon)",
        "description": (
            "The 2026 Bonny Island Marathon takes place on Saturday, 19 December. The "
            "organiser's race-day information lists a 6:00 am marathon start; the "
            "Discover Bonny listing gives an overall event window of 8:00 am–5:00 pm. "
            "The published route follows the Bonny–Bodo Road and finishes at Government "
            "Girls Secondary School. Registration is free; check the organiser's page "
            "for race-number collection and final race-day instructions."
        ),
    },
    {
        "key": "shiloh-2026-bonny",
        "title": "SHILOH 2026 — Bonny Viewing Centre",
        "category": "community",
        "venue": "Living Faith Church, 39 Cable Road, Bonny Island",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-08T00:00:00+01:00",
        "end": "2026-12-13T23:59:00+01:00",
        "source": "Living Faith Church, 39 Cable Road",
        "url": "https://stayhappening.com/e/shiloh-2026-E2IT02D4JBE",
        "source_url": "https://faithtabernacle.org.ng",
        "verified": False,
        "verified_at": "2026-12-07T06:00:00+00:00",
        "time_tbc": True,
        "poster": "https://www.cmcvellorealumni.org/jb-content/uploads/2026/09/Shiloh-2026-flyer.jpeg",
        "official": False,
        "credit": "Event flyer supplied for the local viewing-centre listing; confirm details with the Bonny host",
        "description": (
            "SHILOH 2026, themed “Far Above”, runs from 8–13 December. A local listing "
            "identifies Living Faith Church at 39 Cable Road, Bonny Island, as a viewing "
            "centre. The published central programme is hosted at Faith Tabernacle, "
            "Canaanland; local viewing-centre session times should be confirmed with the "
            "Bonny church before attending."
        ),
    },
    {
        "key": "battle-of-the-gangs-bonny-2026",
        "title": "Battle of the Gangs 2026",
        "category": "community",
        "venue": "Bonny Island (venue to be confirmed)",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-15T00:00:00+01:00",
        "end": "2026-12-15T23:59:00+01:00",
        "source": "Bonny Local Government Council (reported by ELANHUB Media)",
        "url": "https://elanhub.net/bonny-lg-chairman-approves-n17m-for-battle-of-the-gangs-festive-season-events/",
        "source_url": "https://elanhub.net/bonny-lg-chairman-approves-n17m-for-battle-of-the-gangs-festive-season-events/",
        "verified": False,
        "verified_at": "2026-12-07T06:00:00+00:00",
        "time_tbc": True,
        "price_note": "Admission details not announced",
        "description": (
            "Bonny Local Government announced that the second Battle of the Gangs "
            "cultural competition is scheduled for Tuesday, 15 December 2026. The "
            "published announcement confirms the date but does not provide a public "
            "venue, start time or admission details. This listing is marked for "
            "verification until the organising team confirms those details. Check "
            "the linked report for updates before making plans."
        ),
    },
    {
        "key": "rivers-beach-festival-2027",
        "title": "Rivers Beach Festival & Tourism 2027",
        "category": "arts",
        "venue": "Ngo Beach",
        "city": "Andoni",
        "state": "Rivers",
        "format": "physical",
        "start": "2027-01-02T09:00:00+01:00",
        "end": "2027-01-04T22:00:00+01:00",
        "source": "Rivers Beach Festival & Tourism",
        "url": "https://rivbeachfestandtours.ng/",
        "verified": True,
        "description": (
            "Rivers Beach Festival & Tourism returns to Ngo Beach, Andoni, from 2–4 "
            "January 2027 under the theme “Rivers Coastal Wealth; Unlocking the Blue "
            "Economy”. The organiser publishes vendor, camping and participation "
            "applications on the official site."
        ),
    },
    # --------------------------------------------------------- Port Harcourt
    {
        "key": "renegade-rave-detty-31",
        "title": "Renegade Rave – Ajebo Hustlers & Fave (Detty 31)",
        "category": "nightlife",
        "venue": "JuliRose Hotel and Suites, Uniport",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-04T19:00:00+01:00",
        "end": "2026-12-04T23:00:00+01:00",
        "source": "Vibes Calendar",
        "url": "https://www.vibescalendar.org/port-harcourt",
        "verified": True,
        "description": (
            "Renegade Rave brings Ajebo Hustlers and Fave to JuliRose Hotel and Suites "
            "near UNIPORT for a Detty December night in Port Harcourt. Tickets and entry "
            "terms are published on the organiser's listing."
        ),
    },
    {
        "key": "bass-n-bounce-port-harcourt",
        "title": "Bass 'N Bounce Port Harcourt",
        "category": "nightlife",
        "venue": "Port Harcourt (venue announced by organiser)",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-05T19:00:00+01:00",
        "end": "2026-12-05T23:00:00+01:00",
        "source": "Vibes Calendar",
        "url": "https://www.vibescalendar.org/port-harcourt",
        "verified": False,
        "description": (
            "Rave Experience brings Bass N Bounce to Port Harcourt for a night of heavy "
            "beats and high energy. The exact venue and ticket details are announced by "
            "the organiser."
        ),
    },
    {
        "key": "bonfire-experience-victony-ph",
        "title": "The Bonfire Experience – Victony Live in Port Harcourt",
        "category": "music",
        "venue": "Yakubu Gowon Stadium, Ken Saro-Wiwa Road",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-05T20:00:00+01:00",
        "end": "2026-12-06T01:00:00+01:00",
        "source": "Highlywelcome",
        "url": "https://highlywelcome.com/event/the-bonfire-experience-victony-live-in-port-harcourt",
        "verified": True,
        "description": (
            "Victony headlines The Bonfire Experience at Yakubu Gowon Stadium, presented "
            "by Outlawville with Mainland Block Party and The Plug. Published ticket "
            "options range from Rockstar Wave 1 at NGN 7,500 to group sections, purchased "
            "through Mainland Block Party."
        ),
    },
    {
        "key": "portharcourt-cultural-carnival-2026",
        "title": "Port Harcourt Cultural Carnival",
        "category": "arts",
        "venue": "Yakubu Gowon Stadium",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-13T22:00:00+01:00",
        "end": "2026-12-14T04:00:00+01:00",
        "source": "AllEvents",
        "url": "https://allevents.in/port-harcourt/all",
        "verified": False,
        "description": (
            "A cultural carnival listed at Yakubu Gowon Stadium as part of Port "
            "Harcourt's December programme. Confirm the start time and entry terms with "
            "the organiser before travelling."
        ),
    },
    {
        "key": "festival-of-colours-ph",
        "title": "Festival of Colours",
        "category": "arts",
        "venue": "Borikiri",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-18T18:00:00+01:00",
        "end": "2026-12-18T23:00:00+01:00",
        "source": "AllEvents",
        "url": "https://allevents.in/port-harcourt/all",
        "verified": False,
        "description": (
            "A colour festival listed in Borikiri, Port Harcourt. Venue access and ticket "
            "details are being confirmed with the organiser."
        ),
    },
    {
        "key": "port-harcourt-day-2026",
        "title": "Port Harcourt Day 2026",
        "category": "community",
        "venue": "Elite's Hotel, 10 Enugu Street, Rumuobiakani",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-19T17:00:00+01:00",
        "end": "2026-12-19T23:00:00+01:00",
        "source": "Detty December",
        "url": "https://www.thedettyapp.com/detty-december",
        "verified": True,
        "description": (
            "Port Harcourt Day 2026 brings the city together at Elite's Hotel, Enugu "
            "Street, Rumuobiakani. Tickets are listed at NGN 3,000 by the organiser."
        ),
    },
    {
        "key": "dfc-africa-mega-fight-night",
        "title": "DFC Africa Mega Fight Night",
        "category": "sports",
        "venue": "University of Port Harcourt, Choba",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-26T18:00:00+01:00",
        "end": "2026-12-26T23:00:00+01:00",
        "source": "Punch Nigeria",
        "url": "https://punchng.com/dfc-africa-to-host-mma-fight-night",
        "verified": True,
        "description": (
            "Dynamite Fighting Championship Africa stages a Boxing Day Mega Fight Night "
            "with Juli Rose Hotel and Suites at the University of Port Harcourt, Choba. "
            "Fight card and ticketing details are published by DFC Africa."
        ),
    },
    {
        "key": "opobo-fiesta-2027",
        "title": "Opobo Fiesta 2027 – Tourism, Youth, Entertainment & Heritage",
        "category": "arts",
        "venue": "St. Paul's Waterfront",
        "city": "Opobo",
        "state": "Rivers",
        "format": "physical",
        "start": "2027-01-03T16:30:00+01:00",
        "end": "2027-01-03T22:00:00+01:00",
        "source": "Highlywelcome",
        "url": "https://highlywelcome.com/event/opobo-fiesta-2027-tourism-youth-entertainment-heritage",
        "verified": True,
        "description": (
            "Opobo Fiesta 2027 celebrates tourism, youth, entertainment and heritage at "
            "St. Paul's Waterfront, Opobo Town. Admission is free, with performers "
            "including Wizard Chan and Dandizzy listed by the organiser."
        ),
    },
    {
        "key": "urban-rave-ph",
        "title": "Urban Rave Port Harcourt",
        "category": "nightlife",
        "venue": "Professional Carwash Field, Kingsview Hotel Junction, Eliozu",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-24T20:00:00+01:00",
        "end": "2026-12-25T01:00:00+01:00",
        "source": "Detty December",
        "url": "https://www.thedettyapp.com/detty-december",
        "verified": True,
        "description": (
            "Urban Rave takes over the Professional Carwash Field at Kingsview Hotel "
            "Junction, Eliozu. The organiser lists entry as free."
        ),
    },
    {
        "key": "charity-street-festival-ph",
        "title": "Charity Street Festival",
        "category": "community",
        "venue": "Peter Odili Road, Trans Amadi",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-19T16:25:00+01:00",
        "end": "2026-12-19T22:00:00+01:00",
        "source": "Happening Next Port Harcourt",
        "url": "https://happeningnext.com/port+harcourt",
        "verified": False,
        "description": (
            "A community street festival along Peter Odili Road, Trans Amadi. Programme "
            "and access details are being confirmed with the organisers."
        ),
    },
    # --------------------------------------------------------------- Nigeria
    {
        "key": "art-of-technology-lagos-8",
        "title": "Art of Technology Lagos 8.0",
        "category": "technology",
        "venue": "Landmark Event Centre",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2026-12-03T09:00:00+01:00",
        "end": "2026-12-03T17:00:00+01:00",
        "source": "StartupJobs Nigeria",
        "url": "https://www.startupjobs.ng/events/1311-art-of-technology-lagos-8-0",
        "verified": True,
        "description": (
            "Art of Technology Lagos 8.0 convenes founders, investors and technology "
            "leaders at Landmark Event Centre, organised by Eko Innovation Centre. "
            "Registration is handled through the organiser's event listing."
        ),
    },
    {
        "key": "devfest-enugu-2026",
        "title": "DevFest Enugu 2026",
        "category": "technology",
        "venue": "Hotel Sylvia",
        "city": "Enugu",
        "state": "Enugu",
        "format": "physical",
        "start": "2026-12-04T09:00:00+01:00",
        "end": "2026-12-05T16:00:00+01:00",
        "source": "StartupJobs Nigeria",
        "url": "https://www.startupjobs.ng/events/1312-devfest-enugu-2026",
        "verified": True,
        "description": (
            "GDG Enugu hosts DevFest Enugu 2026 across two days at Hotel Sylvia, with "
            "sessions on Google technologies, AI, community and career development."
        ),
    },
    {
        "key": "exit-readiness-masterclass",
        "title": "Insider Series: Exit Readiness Masterclass for Founders",
        "category": "business",
        "venue": "Hub One",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2026-12-04T16:00:00+01:00",
        "end": "2026-12-04T18:00:00+01:00",
        "source": "StartupJobs Nigeria",
        "url": "https://www.startupjobs.ng/events/5551-insider-series-exit-readiness-masterclass-for-founders",
        "verified": True,
        "description": (
            "Hub One hosts a founder-focused masterclass on preparing a business for "
            "exit, covering readiness, documentation and investor expectations."
        ),
    },
    {
        "key": "stellar-builders-showcase",
        "title": "Stellar Builders Showcase",
        "category": "business",
        "venue": "The Zone",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2026-12-05T10:00:00+01:00",
        "end": "2026-12-05T15:00:00+01:00",
        "source": "StartupJobs Nigeria",
        "url": "https://www.startupjobs.ng/events/6588-stellar-builders-showcase",
        "verified": True,
        "description": (
            "Stellar West Africa Chapter hosts a builders' showcase at The Zone, giving "
            "teams a stage to demo products and meet the local builder community."
        ),
    },
    {
        "key": "ai-meet-abuja-december",
        "title": "AI Meet Abuja, December Edition",
        "category": "technology",
        "venue": "Impact Hub Abuja",
        "city": "Abuja",
        "state": "Federal Capital Territory",
        "format": "physical",
        "start": "2026-12-05T13:00:00+01:00",
        "end": "2026-12-05T16:00:00+01:00",
        "source": "StartupJobs Nigeria",
        "url": "https://www.startupjobs.ng/events/6793-ai-meet-abuja-december-edition",
        "verified": True,
        "description": (
            "1TalentAfrica and Impact Hub Abuja host the December edition of AI Meet "
            "Abuja, a community meetup for people building with and learning about "
            "artificial intelligence."
        ),
    },
    {
        "key": "n8n-show-and-tell-ph",
        "title": "n8n Show & Tell · Port Harcourt",
        "category": "technology",
        "venue": "Whitehat Innovative Ltd, Rumuworgu Plaza, Ada-George Road",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-11T15:30:00+01:00",
        "end": "2026-12-11T16:30:00+01:00",
        "source": "StartupJobs Nigeria",
        "url": "https://www.startupjobs.ng/events/5332-n8n-show-tell-port-harcourt",
        "verified": True,
        "description": (
            "The n8n community in Port Harcourt shares automations and agent workflows "
            "at Whitehat Innovative Ltd. Bring a laptop and a workflow to show."
        ),
    },
    {
        "key": "kiro-nights-ph",
        "title": "Kiro Nights: Suya + Code + Community",
        "category": "technology",
        "venue": "Port Harcourt (venue announced by organiser)",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-11T16:00:00+01:00",
        "end": "2026-12-11T19:00:00+01:00",
        "source": "StartupJobs Nigeria",
        "url": "https://www.startupjobs.ng/events/6326-kiro-nights-suya-code-community-feat-tech-meets-society",
        "verified": False,
        "description": (
            "AWS User Group Women Port Harcourt and Tech Meets Society host an evening of "
            "suya, code and community. The exact venue is shared with registered "
            "attendees."
        ),
    },
    {
        "key": "devfest-benin-2026",
        "title": "DevFest Benin 2026",
        "category": "technology",
        "venue": "Victor Uwaifo Creative Hub & Sound Stage",
        "city": "Benin City",
        "state": "Edo",
        "format": "physical",
        "start": "2026-12-12T10:00:00+01:00",
        "end": "2026-12-12T16:00:00+01:00",
        "source": "StartupJobs Nigeria",
        "url": "https://www.startupjobs.ng/events/3660-devfest-benin-2026",
        "verified": True,
        "description": (
            "GDG Benin brings DevFest 2026 to the Victor Uwaifo Creative Hub & Sound "
            "Stage for a day of developer talks, workshops and community networking."
        ),
    },
    {
        "key": "codex-community-meetup-lagos",
        "title": "Codex Community Meetup & Lightning Talks – Lagos",
        "category": "technology",
        "venue": "Ikeja, Lagos (venue shared with registrants)",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2026-12-12T10:00:00+01:00",
        "end": "2026-12-12T14:00:00+01:00",
        "source": "DevNigeria",
        "url": "https://devnigeria.com/events/codex-meetup-lightning-talks-lagos-2026-12-12",
        "verified": True,
        "description": (
            "Codex Community Nigeria hosts a Lagos meetup with lightning talks from "
            "builders, followed by open networking. Register through DevNigeria."
        ),
    },
    {
        "key": "grafana-friends-nigeria",
        "title": "Grafana & Friends Nigeria: Observability at Scale",
        "category": "technology",
        "venue": "theBUNKer, Yaba",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2026-12-19T09:00:00+01:00",
        "end": "2026-12-19T12:00:00+01:00",
        "source": "StartupJobs Nigeria",
        "url": "https://www.startupjobs.ng/events/6589-grafana-friends-nigeria-observability-at-scale",
        "verified": True,
        "description": (
            "Grafana & Friends Nigeria meets at theBUNKer, Yaba, for a morning on "
            "observability at scale — metrics, logs, tracing and operating reliable "
            "systems."
        ),
    },
    {
        "key": "clawcon-lagos-2027",
        "title": "ClawCon Lagos",
        "category": "technology",
        "venue": "University of Lagos (UNILAG)",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2027-02-18T14:00:00+01:00",
        "end": "2027-02-18T18:00:00+01:00",
        "source": "StartupJobs Nigeria",
        "url": "https://www.startupjobs.ng/events/2388-clawcon-lagos",
        "verified": True,
        "description": (
            "ClawCon Lagos brings its builder conference to the University of Lagos for "
            "an afternoon of technical talks and community sessions."
        ),
    },
    {
        "key": "beyond-generic-ai",
        "title": "Beyond Generic AI",
        "category": "technology",
        "venue": "Online",
        "city": "Online",
        "state": "Nigeria",
        "format": "online",
        "start": "2026-12-05T17:00:00+01:00",
        "end": "2026-12-05T19:00:00+01:00",
        "source": "DevNigeria",
        "url": "https://devnigeria.com/events/africoders-ai-build-week-4",
        "verified": True,
        "description": (
            "Week 4 of the Africoders AI Build Programme moves beyond generic AI prompts "
            "into shipped products. Attendance is virtual and free to the community."
        ),
    },
    {
        "key": "africoders-ai-build-challenge",
        "title": "Africoders AI Build Challenge",
        "category": "technology",
        "venue": "Online",
        "city": "Online",
        "state": "Nigeria",
        "format": "online",
        "start": "2026-12-19T10:00:00+01:00",
        "end": "2026-12-19T15:00:00+01:00",
        "source": "DevNigeria",
        "url": "https://devnigeria.com/events/december-ai-build-challenge-2026",
        "verified": True,
        "description": (
            "A practical showcase for the Africoders AI Build Programme. The organiser "
            "lists a proposed prize pool of NGN 500,000 across five projects; builders "
            "can enter whether or not they joined the programme."
        ),
    },
    # ------------------------------------------------------------ past archive
    {
        "key": "devfest-bonny-2026",
        "title": "DevFest Bonny 2026",
        "category": "technology",
        "venue": "Cedars Productivity Centre, Moore Jackson Street",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-10-10T10:00:00+01:00",
        "end": "2026-10-10T13:30:00+01:00",
        "source": "GDG Bonny Island",
        "url": "https://gdg.community.dev/events/details/google-gdg-bonny-island-presents-devfest-bonny-2026/",
        "verified": True,
        "description": (
            "GDG Bonny Island's DevFest 2026 brought the community together at Cedars "
            "Productivity Centre for AI, Gemini, design, web and hands-on workshops. The "
            "event has concluded."
        ),
    },
    {
        "key": "build-with-ai-bonny-2026",
        "title": "Build With AI 2026",
        "category": "technology",
        "venue": "Cedars Hub, MorJackson Road",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-05-23T08:30:00+01:00",
        "end": "2026-05-23T13:00:00+01:00",
        "source": "GDG Bonny Island",
        "url": "https://gdg.community.dev/events/details/google-gdg-bonny-island-presents-build-with-ai-2026/",
        "verified": True,
        "description": (
            "An immersive, expert-led Google AI workshop hosted by GDG Bonny Island at "
            "Cedars Hub. The 2026 edition has concluded."
        ),
    },
    {
        "key": "riff-2026",
        "title": "Rivers International Film Festival (RIFF 2026)",
        "category": "arts",
        "venue": "Ibanise Hall, Bonny Island",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-10-29T08:00:00+01:00",
        "end": "2026-11-01T17:00:00+01:00",
        "source": "Rivers International Film Festival",
        "url": "https://www.riffestivals.com/",
        "verified": True,
        "verified_at": "2026-12-07T06:00:00+00:00",
        "time_tbc": True,
        "poster": "/event-images/riff-2026-official-flyer.webp",
        "official": True,
        "credit": "Official RIFF 2026 event flyer (Rivers International Film Festival / Discover Bonny)",
        "description": (
            "The fourth Rivers International Film Festival ran from 29 October to "
            "1 November 2026. The festival website describes a four-day programme of "
            "international film screenings, workshops, panels and mentorship. This "
            "edition has concluded; the linked artwork is an archive photograph, not "
            "a 2026 event poster."
        ),
    },
    {
        "key": "bitis-2026",
        "title": "Bonny Island Investment & Tourism Summit (BITIS) 2026",
        "category": "business",
        "venue": "Bonny Island",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-08-18T09:00:00+01:00",
        "end": "2026-08-20T17:00:00+01:00",
        "source": "Discover Bonny",
        "url": "https://discoverbonny.com/bonny-island-investment-and-tourism-summit",
        "verified": True,
        "verified_at": "2026-12-07T06:00:00+00:00",
        "poster": "/event-images/bitis-2026.webp",
        "official": True,
        "credit": "Official BITIS 2026 summit flyer (Discover Bonny)",
        "gallery": [
            "https://res.cloudinary.com/b9m6glxq/image/upload/v1785930372/discoverbonny/admin-uploads/images/august_tour_1%20Large.jpeg-1785930371.jpg"
        ],
        "description": (
            "The Bonny Island Investment & Tourism Summit took place from 18–20 August "
            "2026 on Bonny Island. The three-day programme brought together government, "
            "industry, investors and community stakeholders around tourism, investment "
            "and the island's development. This edition has concluded."
        ),
    },
    {
        "key": "clean-bonny-initiative-2026",
        "title": "Clean Bonny Initiative",
        "category": "community",
        "venue": "Abalamabie Road",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-04-22T09:00:00+01:00",
        "end": "2026-04-25T15:00:00+01:00",
        "source": "Discover Bonny",
        "url": "https://discoverbonny.com/events/clean-bonny-initiative",
        "verified": True,
        "description": (
            "A community clean-up and environmental awareness programme along "
            "Abalamabie Road, Bonny Island."
        ),
    },
    {
        "key": "discovery-heritage-tour-2026",
        "title": "Discovery and Heritage Tour",
        "category": "arts",
        "venue": "Bonny Island",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-07-05T09:00:00+01:00",
        "end": "2026-07-08T17:00:00+01:00",
        "source": "Discover Bonny",
        "url": "https://discoverbonny.com/events/discovery-and-heritage-tour",
        "verified": True,
        "description": (
            "A guided heritage tour exploring Bonny Island's landmarks, history and "
            "cultural sites."
        ),
    },
    {
        "key": "practical-nigerian-content-forum-2026",
        "title": "Practical Nigerian Content Forum",
        "category": "business",
        "venue": "Nigerian Content Development and Monitoring Board",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-11-29T18:30:00+01:00",
        "end": "2026-11-29T21:30:00+01:00",
        "source": "Happening Next Port Harcourt",
        "url": "https://happeningnext.com/port+harcourt",
        "verified": False,
        "description": (
            "A forum on practical Nigerian content hosted at the Nigerian Content "
            "Development and Monitoring Board in Port Harcourt. The listing has "
            "concluded; details were not independently confirmed."
        ),
    },
    {
        "key": "women-converge-2026",
        "title": "Women Converge 2026: The Woman in an Evolving World",
        "category": "business",
        "venue": "Alfred Diette Spiff Sport Complex",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-11-26T09:00:00+01:00",
        "end": "2026-11-26T16:00:00+01:00",
        "source": "Happening Next Port Harcourt",
        "url": "https://happeningnext.com/port+harcourt",
        "verified": False,
        "description": (
            "Women Converge 2026 gathered women in business, leadership and community at "
            "the Alfred Diette Spiff Sport Complex. The event has concluded."
        ),
    },
    {
        "key": "bonny-kingdom-escape-2026",
        "title": "Bonny Kingdom Escape",
        "category": "arts",
        "venue": "Bonny Island",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-09-11T08:00:00+01:00",
        "end": "2026-09-13T18:00:00+01:00",
        "source": "Discover Bonny",
        "url": "https://discoverbonny.com/events/bonny-kingdom-escape",
        "verified": True,
        "verified_at": "2026-12-07T06:00:00+00:00",
        "poster": "https://res.cloudinary.com/b9m6glxq/image/upload/v1788457553/discoverbonny/admin-uploads/images/Image_20260903_184508_807.png-1788457553.webp",
        "official": True,
        "credit": "Official Bonny Kingdom Escape event artwork (Discover Bonny)",
        "description": (
            "Bonny Kingdom Escape was a three-day guided island experience held from "
            "11–13 September 2026, 8:00 am–6:00 pm. The published itinerary included "
            "heritage landmarks, Finima Nature Park, accommodation, tour guides and "
            "cultural experiences. This edition has concluded."
        ),
    },
    # ------------------------------------------- additional verified listings
    {
        "key": "wealth-force-2026",
        "title": "Wealth Force 2026",
        "category": "business",
        "venue": "People's Club Event Center, 40 Rumola Road",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-12T10:00:00+01:00",
        "end": "2026-12-12T23:59:00+01:00",
        "source": "ROCKBANQ",
        "url": "https://www.buildavault.com.ng/",
        "verified": True,
        "description": (
            "ROCKBANQ hosts the in-person day of Wealth Force 2026 at People's Club "
            "Event Center, Rumola Road, Port Harcourt, from 10:00. Published tiers are "
            "Executive at NGN 25,000, a group of five at NGN 75,000 and VIP at NGN "
            "125,000; a separate virtual day is free. The organiser lists the closing "
            "time on the ticket page."
        ),
    },
    {
        "key": "gdg-cloud-ph-ai-series-03",
        "title": "From Developer to AI Engineer — Session 03: Prompt Engineering",
        "category": "technology",
        "venue": "Online (live stream)",
        "city": "Online",
        "state": "Rivers",
        "format": "online",
        "start": "2027-01-02T13:00:00+01:00",
        "end": "2027-01-02T14:00:00+01:00",
        "source": "GDG Cloud Port Harcourt",
        "url": "https://gdg.community.dev/events/details/google-gdg-cloud-port-harcourt-presents-from-developer-to-ai-engineer-biweekly-live-developer-series-2027-01-02/",
        "verified": True,
        "description": (
            "Session 03 of GDG Cloud Port Harcourt's biweekly developer series covers "
            "prompt engineering, with Adefisayo Adejumo. The one-hour session is free "
            "and runs online from 1:00 pm WAT; RSVP on the GDG event page for the "
            "joining link."
        ),
    },
    {
        "key": "guaranty-sight-eye-program-2027",
        "title": "Guaranty Sight Eye Program — Vision Corridor Launch",
        "category": "community",
        "venue": "Special School for Handicapped Children, 68 Creek Road",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2027-01-28T13:00:00+01:00",
        "end": "2027-01-28T16:00:00+01:00",
        "source": "Guaranty Sight Africa",
        "url": "https://www.eventbrite.com/e/guaranty-sight-eye-program-tickets-1996248613340",
        "verified": True,
        "description": (
            "Guaranty Sight Africa launches its Vision Corridor with an afternoon "
            "programme at the Special School for Handicapped Children on Creek Road, "
            "Port Harcourt. Attendance is free with optional donations; the organiser's "
            "Eventbrite page carries the agenda and speakers."
        ),
    },
    {
        "key": "finima-heritage-meeting-2027",
        "title": "The Vision of the Amadabo of Finima — Heritage Meeting",
        "category": "community",
        "venue": "Town Hall, Finima",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2027-01-03T15:00:00+01:00",
        "end": "2027-01-03T20:00:00+01:00",
        "source": "Finima community",
        "url": "https://www.finima.net/events/the-vision-of-the-amadabo-of-finima-the-heritage-meeting/",
        "verified": True,
        "description": (
            "The Palace of the Amadabo of Finima hosts the monthly Heritage Meeting at "
            "the Finima Town Hall, Bonny Island, from 3:00 pm to 8:00 pm. The community "
            "calendar repeats it on the first Sunday of each month, including 7 February "
            "and 7 March 2027; attendance is free."
        ),
    },
    {
        "key": "ai-for-good-nigeria-2026",
        "title": "AI for Good Nigeria Summit 2026",
        "category": "technology",
        "venue": "Bola Ahmed Tinubu International Conference Centre",
        "city": "Abuja",
        "state": "Federal Capital Territory",
        "format": "physical",
        "start": "2026-12-09T08:00:00+01:00",
        "end": "2026-12-10T17:00:00+01:00",
        "source": "Close the Gap Initiative",
        "url": "https://www.aiforgood.ng/",
        "verified": True,
        "description": (
            "Close the Gap Initiative convenes the AI for Good Nigeria Summit at the "
            "Bola Ahmed Tinubu International Conference Centre, Abuja, on 9–10 December "
            "2026. Registration opens at 8:00 am on day one with the opening session at "
            "9:00 am; the organiser publishes the full agenda and registration form "
            "online."
        ),
    },
    {
        "key": "nigeria-2-leadership-summit-2026",
        "title": "Nigeria 2.0 — Nigerian Leadership Business Summit 2026",
        "category": "business",
        "venue": "Eko Convention Centre",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2026-12-10T09:00:00+01:00",
        "end": "2026-12-10T17:00:00+01:00",
        "source": "HBC Business Help",
        "url": "https://www.nlbs.com.ng/",
        "verified": True,
        "description": (
            "Nigeria 2.0 brings the Nigerian Leadership Business Summit to Eko "
            "Convention Centre, Lagos, on 10 December 2026 from 9:00 am to 5:00 pm. "
            "Entry is paid; the organiser displays current class prices at the payment "
            "step on its registration page."
        ),
    },
    {
        "key": "lagos-finance-summit-2027",
        "title": "Lagos Finance Summit 2027",
        "category": "business",
        "venue": "Landmark Event Centre, Victoria Island",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2027-03-03T10:00:00+01:00",
        "end": "2027-03-05T23:00:00+01:00",
        "source": "LFS Events",
        "url": "https://lfs2026.com/",
        "verified": True,
        "description": (
            "Lagos Finance Summit 2027 runs 3–5 March at Landmark Event Centre, "
            "Victoria Island, with a welcome party on 3 March and exhibition doors "
            "from 10:00 am on 4–5 March. A free expo pass is listed alongside paid "
            "passes at NGN 5,000, NGN 50,000 and NGN 250,000 at current early rates."
        ),
    },
    {
        "key": "nies-2027",
        "title": "Nigeria International Energy Summit (NIES) 2027",
        "category": "business",
        "venue": "State House and Bola Ahmed Tinubu International Conference Centre",
        "city": "Abuja",
        "state": "Federal Capital Territory",
        "format": "physical",
        "start": "2027-03-15T09:00:00+01:00",
        "end": "2027-03-18T17:00:00+01:00",
        "source": "Nigeria International Energy Summit",
        "url": "https://nigeriaenergysummit.com/",
        "verified": True,
        "description": (
            "The Nigeria International Energy Summit returns to Abuja from 15–18 March "
            "2027 at the State House and the Bola Ahmed Tinubu International Conference "
            "Centre. Published rates are NGN 4,499 plus VAT for visitors, US$1,500 plus "
            "VAT for delegates and US$10,000 plus VAT for VIP access."
        ),
    },
    {
        "key": "tech-unite-africa-2027",
        "title": "Tech Unite Africa 2027 (6th Edition)",
        "category": "technology",
        "venue": "Oriental Hotel, Victoria Island",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2027-03-24T09:00:00+01:00",
        "end": "2027-03-25T17:00:00+01:00",
        "source": "T.U.A Events",
        "url": "https://techuniteafrica.com/",
        "verified": True,
        "description": (
            "Tech Unite Africa returns for its sixth edition at Oriental Hotel, "
            "Victoria Island, Lagos, on 24–25 March 2027. Doors open at 9:00 am both "
            "days; register through the organiser's Eventpadi page. Attendee pricing is "
            "published on the registration page."
        ),
    },
    {
        "key": "ndi-igbo-cultural-carnival-2026",
        "title": "NDI-IGBO Worldwide Cultural Carnival 2026",
        "category": "arts",
        "venue": "Michael Okpara Square",
        "city": "Enugu",
        "state": "Enugu",
        "format": "physical",
        "start": "2026-12-28T09:00:00+01:00",
        "end": "2026-12-30T22:00:00+01:00",
        "source": "Ndi-Igbo Worldwide Cultural Carnival",
        "url": "https://ndigbofest.com/",
        "verified": True,
        "description": (
            "The Ndi-Igbo Worldwide Cultural Carnival runs 28–30 December 2026 at "
            "Michael Okpara Square, Enugu. Days one and two open at 9:00 am and 10:00 "
            "am respectively, with the closing gala at 7:00 pm on day three. Entry is "
            "free; vendor booths are NGN 15,000 per day."
        ),
    },
    {
        "key": "itoro-the-musical-2026",
        "title": "ITORO! The Musical",
        "category": "arts",
        "venue": "Terra Kulture Arena, Victoria Island",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2026-12-26T15:00:00+01:00",
        "end": "2027-01-10T19:00:00+01:00",
        "source": "Terra Kulture",
        "url": "http://www.terrakulture.com/",
        "verified": True,
        "description": (
            "BAP Productions stages ITORO! The Musical at Terra Kulture Arena, Victoria "
            "Island, from 26 December 2026 to 10 January 2027. Showtimes are 3:00 pm "
            "and 7:00 pm; tickets start from NGN 20,000 on the venue's website."
        ),
    },
    {
        "key": "akwa-ibom-christmas-carols-2026",
        "title": "Akwa Ibom Christmas Carols Festival 2026",
        "category": "music",
        "venue": "Amphitheatre, Unity Park",
        "city": "Uyo",
        "state": "Akwa Ibom",
        "format": "physical",
        "start": "2026-12-18T18:00:00+01:00",
        "end": "2026-12-18T23:59:00+01:00",
        "source": "Akwa Ibom State Government",
        "url": "https://ibomfest.akwaibomstate.gov.ng/carol-night",
        "verified": True,
        "description": (
            "The Akwa Ibom Christmas Carols Festival takes place on 18 December 2026 "
            "at the Unity Park Amphitheatre, Uyo, under the theme “Peace on Earth, "
            "Goodwill to Men”. Entry is free; the state festival page publishes the "
            "date and venue, with the exact start time and artistes announced closer "
            "to the event."
        ),
    },
    {
        "key": "homecoming-2-masks-2026",
        "title": "Homecoming — 2 Masks & a Griot",
        "category": "arts",
        "venue": "The Amphitheatre, Village Arts Campus",
        "city": "Abuja",
        "state": "Federal Capital Territory",
        "format": "physical",
        "start": "2026-12-18T19:00:00+01:00",
        "end": "2026-12-27T18:00:00+01:00",
        "source": "2 Masks & a Griot",
        "url": "https://2mg.ng/",
        "verified": True,
        "description": (
            "2 Masks & a Griot presents Homecoming at The Amphitheatre, Village Arts "
            "Campus, Abuja, from 18–27 December 2026. Friday performances are at 7:00 "
            "pm, with Saturday and Sunday shows at 3:00 pm and 6:00 pm. Tickets start "
            "from NGN 6,500, with a NGN 20,000 family bundle for four."
        ),
    },
    {
        "key": "wofbec-2027",
        "title": "WOFBEC 2027 — World Faith Believers' Convention",
        "category": "community",
        "venue": "The Covenant Place, Iganmu",
        "city": "Lagos",
        "state": "Lagos",
        "format": "hybrid",
        "start": "2027-01-02T17:00:00+01:00",
        "end": "2027-01-10T16:00:00+01:00",
        "source": "The Covenant Nation",
        "url": "https://wofbec.org/",
        "verified": True,
        "description": (
            "WOFBEC 2027 runs from 2–10 January at The Covenant Place, Iganmu, Lagos, "
            "opening at 5:00 pm on 2 January and closing at 4:00 pm on 10 January. The "
            "Final Night holds at Tafawa Balewa Square, and the Teens edition opens at "
            "9:00 am on 9 January. Attendance is free, with free live streams for "
            "online viewers."
        ),
    },
    {
        "key": "global-power-platform-aba-2027",
        "title": "Global Power Platform & Agentic AI Summit Aba 2027",
        "category": "technology",
        "venue": "ICT Centre, Ogbonnaya Onu Polytechnic, 119 Aba-Owerri Road",
        "city": "Aba",
        "state": "Abia",
        "format": "physical",
        "start": "2027-02-19T08:00:00+01:00",
        "end": "2027-02-19T18:00:00+01:00",
        "source": "Chimeo IT Consultancy",
        "url": "https://luma.com/70mcdv53",
        "verified": True,
        "description": (
            "Chimeo IT Consultancy hosts the Global Power Platform & Agentic AI Summit "
            "at the ICT Centre, Ogbonnaya Onu Polytechnic, Aba, on 19 February 2027 "
            "from 8:00 am to 6:00 pm. Admission is free with limited seats; request a "
            "place through the organiser's Luma page."
        ),
    },
    {
        "key": "learnstar-creative-summit-2027",
        "title": "Learnstar Creative Summit 3.0",
        "category": "business",
        "venue": "Lagos Oriental Hotel, 3 Lekki-Epe Expressway",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2027-02-19T18:00:00+01:00",
        "end": "2027-02-20T18:00:00+01:00",
        "source": "Learnstar",
        "url": "https://lcs.learnstar.co/",
        "verified": True,
        "description": (
            "Learnstar Creative Summit 3.0 takes place at Lagos Oriental Hotel on "
            "19–20 February 2027. The Creative Capital Forum is invitation-only and "
            "capped at 150 on 19 February, while the main summit opens at 10:20 am on "
            "20 February with free registration; paid Deal Room access is separate."
        ),
    },
    {
        "key": "sporting-lagos-vs-plateau-2027",
        "title": "Sporting Lagos vs Plateau United — NPFL",
        "category": "sports",
        "venue": "Onikan Stadium (Mobolaji Johnson Arena), Lagos Island",
        "city": "Lagos",
        "state": "Lagos",
        "format": "physical",
        "start": "2027-03-07T15:00:00+01:00",
        "end": "2027-03-07T18:00:00+01:00",
        "source": "Sporting Lagos FC",
        "url": "https://www.sportinglagos.com/tickets",
        "verified": True,
        "description": (
            "Sporting Lagos host Plateau United in the Nigeria Premier Football "
            "League on Sunday 7 March 2027 at Onikan Stadium, Lagos Island, kick-off "
            "3:00 pm. The club's ticket page publishes matchday access; prices were "
            "not yet released when this listing was checked."
        ),
    },
    {
        "key": "npa-ph-polo-2027",
        "title": "2027 NPA Port Harcourt International Polo Tournament",
        "category": "sports",
        "venue": "Port Harcourt Polo Club, Tombia Street, GRA Phase II",
        "city": "Port Harcourt",
        "state": "Rivers",
        "format": "physical",
        "start": "2027-01-03T10:00:00+01:00",
        "end": "2027-01-09T18:00:00+01:00",
        "source": "Highlywelcome",
        "url": "https://highlywelcome.com/event/2027-npa-port-harcourt-international-polo-tournament",
        "verified": False,
        "description": (
            "The NPA Port Harcourt International Polo Tournament is listed for 3–9 "
            "January 2027 at Port Harcourt Polo Club, Tombia Street, GRA Phase II, "
            "with general admission listed as free. The club's 2026 tournament ran in "
            "mid-January, so confirm the 2027 dates with the club before travelling; "
            "this listing is marked for verification."
        ),
    },
    {
        "key": "victor-ikpeba-5-a-side-2026",
        "title": "Victor Ikpeba 5-A-Side Football Tournament",
        "category": "sports",
        "venue": "Bonny Government School",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-10T00:00:00+01:00",
        "end": "2026-12-12T23:59:00+01:00",
        "source": "New Telegraph",
        "url": "https://newtelegraphng.com/teams-mikel-finima-listed-for-victor-ikpeba-5-a-side-in-bonny-island/",
        "source_url": "https://www.thetidenewsonline.com/2026/11/ikpeba-5-aside-to-honour-bonny-monarch/",
        "verified": True,
        "verified_at": "2026-12-07T06:00:00+00:00",
        "time_tbc": True,
        "price_note": "Spectator admission not announced",
        "poster": "https://www.justliberationnews.com/admin/image/victor_ikpeda1732683343.jpeg",
        "official": False,
        "credit": "Tournament image supplied from local news coverage; not an organiser-issued flyer",
        "description": (
            "The Victor Ikpeba 5-A-Side tournament is scheduled for 10–12 December "
            "2026 at Bonny Government School. The 2026 edition honours the Bonny "
            "monarch and marks the 30th anniversary of his accession. Sixteen teams "
            "were reported as confirmed. The exact daily kick-off times and spectator "
            "admission terms were not stated in the reports; confirm locally before "
            "attending. GateTix does not issue tickets for this external event."
        ),
    },
    {
        "key": "bonny-kingdom-boat-regatta-2026",
        "title": "Bonny Kingdom Boat Regatta — Fourth Edition",
        "category": "arts",
        "venue": "Bonny Kingdom waterways (spectator venue to be confirmed)",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-12-26T00:00:00+01:00",
        "end": "2026-12-26T23:59:00+01:00",
        "source": "Bonny FM",
        "url": "https://www.bonnyfm.com/news/features/registration-opens-for-4th-edition-of-bonny-kingdom-boat-regatta/",
        "verified": False,
        "time_tbc": True,
        "price_note": "Spectator admission not announced",
        "poster": "/event-images/bonny-boat-regatta-2026-race.webp",
        "official": True,
        "credit": "Official Bonny Kingdom Boat Regatta event photograph (Grafton Entertainment)",
        "description": (
            "Grafton Entertainment presents the fourth edition of the Bonny Kingdom Boat "
            "Regatta on 26 December 2026, celebrating the island's maritime and cultural "
            "heritage. Fourteen chieftaincy houses are expected to take part. The exact "
            "spectator venue and start time are awaiting organiser confirmation, and public "
            "admission has not been announced. The September 2026 registration deadline "
            "applied to participating chieftaincy houses, not spectators."
        ),
    },
    {
        "key": "nlng-golf-classic-2026",
        "title": "NLNG Golf Classic 2026",
        "category": "sports",
        "venue": "Bonny Island Golf Club",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2026-11-17T00:00:00+01:00",
        "end": "2026-11-21T23:59:00+01:00",
        "source": "News Agency of Nigeria",
        "url": "https://nannews.ng/bala-bamimore-emerge-overall-best-net-winners-at-2026-nlng-golf-classic/",
        "verified": True,
        "time_tbc": True,
        "price_note": "Invitational tournament · spectator pricing not published",
        "poster": "/event-images/nlng-golf-classic-2026.webp",
        "official": True,
        "credit": "Official NLNG Golf Classic 2026 event photograph (NLNG)",
        "description": (
            "The seventh NLNG Golf Classic held at Bonny Island Golf Club from 17–21 "
            "November 2026, bringing together golfers, club members, guests, veterans and "
            "junior and senior caddies. More than 250 golfers were reported at the 2026 "
            "edition, which has concluded. No public spectator pricing was published."
        ),
    },
    {
        "key": "bonny-island-beach-festival-2025",
        "title": "Bonny Island Beach Festival 2025",
        "category": "music",
        "venue": "RA/FNP Beach (venue to be confirmed)",
        "city": "Bonny Island",
        "state": "Rivers",
        "format": "physical",
        "start": "2025-12-28T11:00:00+01:00",
        "end": "2025-12-28T18:00:00+01:00",
        "source": "Christmas in Rivers",
        "url": "https://www.christmasinrivers.com/etn/bonny-island-beach-festival/",
        "verified": False,
        "price_note": "Free entry · Cabanas NGN 150,000",
        "description": (
            "The 2025 Bonny Island Beach Festival brought beach soccer, games, music and "
            "entertainment to Bonny Island on 28 December 2025, from 11:00 am to 6:00 pm. "
            "Entry was advertised as free, with cabanas at NGN 150,000. The listing names "
            "RA/FNP Beach, which has not been independently confirmed. This edition has "
            "concluded; a 2026 edition has not been announced."
        ),
    },
]


def get_or_create_editorial(db) -> User:
    """Return a non-login system owner for curated event records.

    Earlier versions used a fixed password in source control. Disable and
    rotate that account when the seeder runs so the public repository never
    provides credentials for an active organiser account.
    """
    user = db.scalar(select(User).where(User.email == EDITORIAL["email"]))
    if user is None:
        user = User(
            name=EDITORIAL["name"],
            email=EDITORIAL["email"],
            hashed_password=hash_password(secrets.token_urlsafe(48)),
            role=UserRole.ORGANISER,
            is_active=False,
            is_email_verified=True,
        )
        db.add(user)
        db.flush()
        return user

    user.hashed_password = hash_password(secrets.token_urlsafe(48))
    user.is_active = False
    user.is_email_verified = True
    return user


def main() -> None:
    db = SessionLocal()
    try:
        editor = get_or_create_editorial(db)
        created = 0
        updated = 0

        for item in CATALOGUE:
            occurrence_key = f"curated:{item['key']}"
            event = db.scalar(select(Event).where(Event.occurrence_key == occurrence_key))
            values = {
                "organiser_id": editor.id,
                "title": item["title"],
                "description": item["description"],
                "venue": item["venue"],
                "city": item["city"],
                "state": item["state"],
                "category": item["category"],
                "currency": "NGN",
                "starts_at": datetime.fromisoformat(item["start"]),
                "ends_at": datetime.fromisoformat(item["end"]),
                "event_format": item["format"],
                "status": EventStatus.PUBLISHED,
                "visibility": "public",
                "is_external": True,
                "external_url": item["url"],
                "source_name": item["source"],
                "source_url": item.get("source_url", item["url"]),
                "poster_url": item.get("poster", event.poster_url if event is not None else None),
                "gallery_urls": item.get("gallery", event.gallery_urls if event is not None else []),
                "flyer_is_official": item.get("official", False),
                "flyer_credit": item.get(
                    "credit", "Illustrative category photograph (Unsplash)"
                ),
                "last_verified_at": datetime.fromisoformat(item.get("verified_at", VERIFIED_AT.isoformat())),
                "verification_status": (
                    "verified" if item["verified"] else "needs_verification"
                ),
                "price_note": item.get("price_note"),
                "time_tbc": item.get("time_tbc", False),
                "occurrence_key": occurrence_key,
            }

            if event is None:
                db.add(Event(**values))
                created += 1
            else:
                for field, value in values.items():
                    setattr(event, field, value)
                updated += 1

        db.commit()
        print(f"Curated listings ready: {created} created, {updated} updated.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
