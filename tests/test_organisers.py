from app.models.enums import UserRole

API = "/api/v1"


APPLICATION_DETAILS = {
    "organisation_type": "event_company",
    "registration_status": "registered",
    "contact_name": "Ada Okoro",
    "contact_role": "Operations Lead",
    "contact_email": "ada@example.com",
    "contact_phone": "+234 801 234 5678",
    "city": "Bonny Island",
    "state": "Rivers",
    "website": "https://example.com",
    "instagram_url": "https://instagram.com/example",
    "facebook_url": "",
    "linkedin_url": "",
    "event_categories": ["music", "community"],
    "event_frequency": "3_5",
    "expected_audience": "100_500",
    "past_events": "We have organised three community events.",
    "about_events": "We organise live events and community programmes for Bonny residents.",
    "accepted_terms": True,
}


def apply(client, headers, name="Lagos Live Events", details=None):
    payload = {"organisation_name": name, **(details or APPLICATION_DETAILS)}
    return client.post(f"{API}/organisers/apply", json=payload, headers=headers)


def test_an_attendee_can_apply_to_become_an_organiser(client, auth, make_user):
    attendee = make_user()

    response = apply(client, auth(attendee))

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"
    assert body["user_id"] == attendee.id
    assert body["organisation_name"] == "Lagos Live Events"
    assert body["application_details"]["contact_name"] == "Ada Okoro"
    assert body["application_details"]["city"] == "Bonny Island"
    assert body["application_details"]["event_categories"] == ["music", "community"]
    assert body["reviewed_by"] is None


def test_a_second_pending_application_is_refused(client, auth, make_user):
    headers = auth(make_user())
    assert apply(client, headers).status_code == 201

    second = apply(client, headers)

    assert second.status_code == 409
    assert second.json()["detail"] == "You already have a pending application"


def test_a_rejected_applicant_can_apply_again(client, auth, make_user):
    admin = make_user(UserRole.ADMIN)
    headers = auth(make_user())
    application = apply(client, headers).json()
    rejected = client.patch(
        f"{API}/admin/organisers/{application['id']}",
        json={"status": "rejected"},
        headers=auth(admin),
    )
    assert rejected.status_code == 200

    assert apply(client, headers).status_code == 201


def test_only_attendees_can_apply(client, auth, make_user):
    assert apply(client, auth(make_user(UserRole.ORGANISER))).status_code == 403
    assert apply(client, auth(make_user(UserRole.ADMIN))).status_code == 403
    assert apply(client, {}).status_code == 401


def test_the_organisation_name_is_validated(client, auth, make_user):
    response = apply(client, auth(make_user()), name="A")

    assert response.status_code == 422


def test_an_application_requires_a_realistic_set_of_details(client, auth, make_user):
    details = {**APPLICATION_DETAILS, "accepted_terms": False}
    response = apply(client, auth(make_user()), details=details)

    assert response.status_code == 422


def test_an_application_rejects_incomplete_website_urls(client, auth, make_user):
    details = {**APPLICATION_DETAILS, "website": "example.com"}
    response = apply(client, auth(make_user()), details=details)

    assert response.status_code == 422



def test_an_application_rejects_duplicate_event_categories(client, auth, make_user):
    details = {**APPLICATION_DETAILS, "event_categories": ["music", "music"]}
    response = apply(client, auth(make_user()), details=details)

    assert response.status_code == 422
    assert "Choose each event category only once" in str(response.json())



def test_short_past_events_returns_a_field_specific_validation_message(client, auth, make_user):
    details = {**APPLICATION_DETAILS, "past_events": "Hosted 2"}

    response = apply(client, auth(make_user()), details=details)

    assert response.status_code == 422
    errors = response.json()["detail"]
    assert any(
        error["loc"][-1] == "past_events"
        and "at least 10 characters" in error["msg"]
        for error in errors
    )


def test_whitespace_only_past_events_is_rejected_after_trimming(client, auth, make_user):
    details = {**APPLICATION_DETAILS, "past_events": " " * 20}

    response = apply(client, auth(make_user()), details=details)

    assert response.status_code == 422
    errors = response.json()["detail"]
    assert any(
        error["loc"][-1] == "past_events"
        and "at least 10 characters" in error["msg"]
        for error in errors
    )


def test_short_about_events_returns_a_field_specific_validation_message(client, auth, make_user):
    details = {**APPLICATION_DETAILS, "about_events": "We host local events."}

    response = apply(client, auth(make_user()), details=details)

    assert response.status_code == 422
    errors = response.json()["detail"]
    assert any(
        error["loc"][-1] == "about_events"
        and "at least 30 characters" in error["msg"]
        for error in errors
    )
