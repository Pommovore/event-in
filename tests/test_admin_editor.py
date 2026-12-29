"""Lot 3 : éditeur d'événement — paliers, formulaire dynamique, décoration, médias."""

from sqlalchemy import select

from conftest import extract_csrf
from lot2_helpers import verify_user
from lot3_helpers import FAKE_PNG, VALID_PNG, make_event


async def _edit_csrf(client, event_id) -> str:
    """Jeton CSRF lu sur la page d'édition (pose aussi le cookie CSRF)."""
    resp = await client.get(f"/admin/events/{event_id}/edit")
    assert resp.status_code == 200
    return extract_csrf(resp.text)


async def test_tier_crud(client, db_session) -> None:
    """Ajout puis modification (prix, ordre, activation) d'un palier tarifaire."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "tiers-crud")
    csrf = await _edit_csrf(client, event.id)

    resp = await client.post(
        f"/admin/events/{event.id}/tiers",
        data={"csrf_token": csrf, "name": "Tarif normal", "price_eur": "12,50", "sort_order": "1"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    from event_in.models.events import EventPricingTier

    tier = (
        await db_session.execute(
            select(EventPricingTier).where(EventPricingTier.event_id == event.id)
        )
    ).scalar_one()
    assert tier.price_cents == 1250
    assert tier.is_active

    resp = await client.post(
        f"/admin/events/{event.id}/tiers/{tier.id}",
        data={
            "csrf_token": csrf,
            "name": "Tarif réduit",
            "price_eur": "8",
            "sort_order": "2",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    await db_session.refresh(tier)
    assert tier.name == "Tarif réduit"
    assert tier.price_cents == 800
    assert tier.sort_order == 2
    assert tier.is_active is False  # case décochée


async def test_form_schema_validation(client, db_session) -> None:
    """Sauvegarde d'un formulaire dynamique valide ; refus des schémas invalides (400)."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "schema")
    csrf = await _edit_csrf(client, event.id)

    valid = (
        '{"fields":['
        '{"key":"nom","label":"Nom","type":"text","required":true},'
        '{"key":"repas","label":"Repas","type":"select","options":["Végé","Viande"]}'
        "]}"
    )
    resp = await client.post(
        f"/admin/events/{event.id}/form-schema",
        data={"csrf_token": csrf, "schema_json": valid},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    await db_session.refresh(event)
    assert [f["key"] for f in event.form_schema] == ["nom", "repas"]

    # Type inconnu :
    resp = await client.post(
        f"/admin/events/{event.id}/form-schema",
        data={
            "csrf_token": csrf,
            "schema_json": '{"fields":[{"key":"a","label":"A","type":"riche"}]}',
        },
    )
    assert resp.status_code == 400
    # Clés en double :
    resp = await client.post(
        f"/admin/events/{event.id}/form-schema",
        data={
            "csrf_token": csrf,
            "schema_json": (
                '{"fields":[{"key":"a","label":"A","type":"text"},'
                '{"key":"a","label":"A2","type":"number"}]}'
            ),
        },
    )
    assert resp.status_code == 400
    # select sans options :
    resp = await client.post(
        f"/admin/events/{event.id}/form-schema",
        data={
            "csrf_token": csrf,
            "schema_json": '{"fields":[{"key":"s","label":"S","type":"select"}]}',
        },
    )
    assert resp.status_code == 400
    await db_session.refresh(event)
    assert [f["key"] for f in event.form_schema] == ["nom", "repas"]  # inchangé


async def test_theme_colors_and_media(client, db_session) -> None:
    """Couleurs hex validées, upload PNG servi, faux PNG et SVG refusés, traversal 404."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "theme-media")
    csrf = await _edit_csrf(client, event.id)

    # Couleur invalide :
    resp = await client.post(
        f"/admin/events/{event.id}/theme",
        data={"csrf_token": csrf, "primary_color": "#GGGGGG"},
        follow_redirects=False,
    )
    assert resp.status_code == 400

    # Couleurs valides + logo PNG valide :
    resp = await client.post(
        f"/admin/events/{event.id}/theme",
        data={
            "csrf_token": csrf,
            "primary_color": "#FF0000",
            "bg_color": "#112233",
            "text_color": "#EEF",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 400  # #EEF n'est pas #RRGGBB

    resp = await client.post(
        f"/admin/events/{event.id}/theme",
        data={"csrf_token": csrf, "primary_color": "#ff0000"},
        files={"icon": ("logo.png", VALID_PNG, "image/png")},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    await db_session.refresh(event)
    logo = event.theme_config["logo_filename"]
    assert logo.endswith(".png")

    # Le média est servi :
    resp = await client.get(f"/media/{event.id}/{logo}")
    assert resp.status_code == 200
    assert resp.content == VALID_PNG

    # Faux PNG (magic bytes incohérents) :
    resp = await client.post(
        f"/admin/events/{event.id}/theme",
        data={"csrf_token": csrf},
        files={"banner": ("faux.png", FAKE_PNG, "image/png")},
        follow_redirects=False,
    )
    assert resp.status_code == 400

    # SVG refusé (pas de SVG actif) :
    resp = await client.post(
        f"/admin/events/{event.id}/theme",
        data={"csrf_token": csrf},
        files={"icon": ("evil.svg", b"<svg onload='alert(1)'></svg>", "image/svg+xml")},
        follow_redirects=False,
    )
    assert resp.status_code == 400

    # Dépassement de taille (limite de test : 5 Mo) :
    resp = await client.post(
        f"/admin/events/{event.id}/theme",
        data={"csrf_token": csrf},
        files={"banner": ("gros.png", VALID_PNG + b"\x00" * (6 * 1024 * 1024), "image/png")},
        follow_redirects=False,
    )
    assert resp.status_code == 400

    # Path traversal / inconnu : 404.
    assert (await client.get(f"/media/{event.id}/nope.png")).status_code == 404
    resp = await client.get(f"/media/{event.id}/%2e%2e%2f%2e%2e%2fetc%2fpasswd")
    assert resp.status_code == 404


async def test_event_page_applies_theme_and_form_preview(client, db_session) -> None:
    """La page publique applique les variables CSS, la bannière et l'aperçu du formulaire."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "page-theme", title="Fête du village")
    csrf = await _edit_csrf(client, event.id)

    await client.post(
        f"/admin/events/{event.id}/form-schema",
        data={
            "csrf_token": csrf,
            "schema_json": (
                '{"fields":[{"key":"email","label":"Votre courriel",'
                '"type":"email","required":true}]}'
            ),
        },
        follow_redirects=False,
    )
    resp = await client.post(
        f"/admin/events/{event.id}/theme",
        data={
            "csrf_token": csrf,
            "primary_color": "#ABCDEF",
            "bg_color": "#010203",
            "text_color": "#FEDCBA",
        },
        files={"banner": ("b.png", VALID_PNG, "image/png")},
        follow_redirects=False,
    )
    assert resp.status_code == 303

    resp = await client.get("/events/page-theme")
    assert resp.status_code == 200
    # Les couleurs sont normalisées en minuscules à l'enregistrement.
    assert "--event-primary: #abcdef" in resp.text
    assert "--event-bg: #010203" in resp.text
    assert "--event-text: #fedcba" in resp.text
    assert "Votre courriel" in resp.text
    assert f"/media/{event.id}/" in resp.text  # bannière affichée
