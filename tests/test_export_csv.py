"""Lot 4 : export CSV — BOM UTF-8, colonnes dynamiques, anti-injection."""

import csv
import io

from event_in.models.registrations import Registration
from lot2_helpers import verify_user
from lot3_helpers import grant_event_role, make_event


async def test_export_csv(client, db_session) -> None:
    """BOM, en-têtes fixes + dynamiques, rôles cumulés, formules neutralisées."""
    root = await verify_user(client, db_session, "root@example.com", "super-admin")
    event = await make_event(db_session, root.id, "export-csv", title="Export")
    event.form_schema = [
        {"key": "nom", "label": "Nom", "type": "text", "required": True},
        {"key": "note", "label": "Note", "type": "textarea"},
    ]
    await db_session.commit()

    bob = await verify_user(client, db_session, "bob@example.com", "user")
    db_session.add(
        Registration(
            event_id=event.id,
            user_id=bob.id,
            status="confirmed",
            form_answers={"nom": "=SUM(1,2)", "note": "-@danger"},
            amount_due_cents=1200,
            amount_paid_cents=1200,
        )
    )
    await db_session.commit()
    await grant_event_role(db_session, event.id, bob.id, "attendee")
    await grant_event_role(db_session, event.id, bob.id, "crew")

    await verify_user(client, db_session, "root@example.com")
    resp = await client.get(f"/admin/events/{event.id}/export.csv")
    assert resp.status_code == 200
    assert resp.headers["content-disposition"] == 'attachment; filename="inscrits-export-csv.csv"'

    raw = resp.content
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM UTF-8
    text = raw.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    header = rows[0]
    assert header == [
        "user_id",
        "email",
        "nom_affiche",
        "roles_evenement",
        "statut_inscription",
        "montant_du_eur",
        "montant_paye_eur",
        "date_inscription",
        "nom",
        "note",
    ]
    row = rows[1]
    assert row[1] == "bob@example.com"
    assert row[3] == "attendee+crew"  # rôles cumulés
    assert row[4] == "confirmed"
    assert row[5] == "12.00"
    assert row[6] == "12.00"
    # Injection CSV neutralisée par un préfixe apostrophe.
    assert row[8] == "'=SUM(1,2)"
    assert row[9] == "'-@danger"

    # La page participants liste aussi l'inscrit.
    page = await client.get(f"/admin/events/{event.id}/registrations")
    assert page.status_code == 200
    assert "bob@example.com" in page.text
