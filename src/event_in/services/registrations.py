"""Service inscriptions : validation dynamique des réponses et export CSV."""

import csv
import io
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from event_in.models.registrations import Registration

# Préfixes neutralisés contre l'injection CSV (formules exécutées par les tableurs).
_UNSAFE_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

# Statuts considérés comme « inscription active » pour la limite de places.
ACTIVE_STATUSES = ("confirmed", "pending_payment", "pending_validation")


async def active_registrations_count(
    session: AsyncSession, event_id, *, exclude_user_id=None
) -> int:
    """Nombre d'inscriptions actives (`confirmed`/`pending_payment`/`pending_validation`).

    `exclude_user_id` : exclut l'inscription courante (permet de mettre à jour sa
    propre inscription sur un événement déjà complet).
    """
    conditions = [
        Registration.event_id == event_id,
        Registration.status.in_(ACTIVE_STATUSES),
    ]
    if exclude_user_id is not None:
        conditions.append(Registration.user_id != exclude_user_id)
    return (
        await session.execute(select(func.count()).select_from(Registration).where(*conditions))
    ).scalar_one()


async def get_registration(session: AsyncSession, event_id, user_id) -> Registration | None:
    """Inscription existante d'un utilisateur sur un événement, ou None."""
    return (
        await session.execute(
            select(Registration).where(
                Registration.event_id == event_id, Registration.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def registration_stats(session: AsyncSession, event_id) -> dict[str, int]:
    """Statistiques d'inscription : total, confirmés, somme et moyenne versées (centimes).

    La moyenne est arrondie à l'entier le plus proche et vaut 0 si aucun inscrit.
    """
    total, confirmed, total_paid = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(Registration.status == "confirmed"),
                func.coalesce(func.sum(Registration.amount_paid_cents), 0),
            ).where(Registration.event_id == event_id)
        )
    ).one()
    total_paid = int(total_paid)
    return {
        "total_registrations": int(total),
        "confirmed_count": int(confirmed),
        "total_paid_cents": total_paid,
        "average_paid_cents": round(total_paid / total) if total else 0,
    }


def validate_form_answers(form_schema: list[dict], raw: dict[str, str]) -> dict[str, Any]:
    """Valide les réponses du formulaire dynamique (clés `answer_<key>`).

    Retourne le dictionnaire `{clé: valeur normalisée}` ; lève `ValueError`
    (message français) si une réponse est manquante ou de mauvais type.
    """
    answers: dict[str, Any] = {}
    for field in form_schema or []:
        key, label, field_type = field["key"], field["label"], field["type"]
        required = bool(field.get("required"))
        raw_value = raw.get(f"answer_{key}")

        if field_type == "checkbox":
            checked = raw_value is not None
            if required and not checked:
                raise ValueError(f"« {label} » est obligatoire.")
            answers[key] = checked
            continue

        value = (raw_value or "").strip()
        if not value:
            if required:
                raise ValueError(f"« {label} » est obligatoire.")
            continue

        if field_type in ("text", "textarea"):
            answers[key] = value
        elif field_type == "number":
            try:
                answers[key] = int(value)
            except ValueError:
                try:
                    answers[key] = float(value.replace(",", "."))
                except ValueError as exc:
                    raise ValueError(f"« {label} » : nombre attendu.") from exc
        elif field_type == "email":
            if "@" not in value or value.startswith("@") or value.endswith("@"):
                raise ValueError(f"« {label} » : adresse courriel invalide.")
            answers[key] = value
        elif field_type == "select":
            if value not in (field.get("options") or []):
                raise ValueError(f"« {label} » : valeur hors des options proposées.")
            answers[key] = value
        elif field_type == "date":
            try:
                datetime.fromisoformat(value)
            except ValueError as exc:
                raise ValueError(f"« {label} » : date invalide (AAAA-MM-JJ attendu).") from exc
            answers[key] = value
        else:  # pragma: no cover — types fermés par la validation du schéma.
            raise ValueError(f"« {label} » : type de champ inconnu.")
    return answers


def compute_registration_status(amount_due_cents: int, manual_validation_only: bool) -> str:
    """Statut résultant d'une soumission d'inscription selon montant et validation."""
    if amount_due_cents > 0:
        return "pending_payment"
    return "pending_validation" if manual_validation_only else "confirmed"


def _csv_cell(value: object) -> str:
    """Convertit une cellule en texte, neutralisée contre l'injection CSV."""
    text = "" if value is None else str(value)
    if text and text[0] in _UNSAFE_PREFIXES:
        text = "'" + text
    return text


def build_registrations_csv(form_schema: list[dict], rows: list[dict[str, Any]]) -> str:
    """Construit l'export CSV ; chaque ligne doit porter les clés documentées par la route.

    Colonnes fixes : user_id, email, nom_affiche, roles_evenement, statut_inscription,
    montant_du_eur, montant_paye_eur, date_inscription — puis une colonne par champ
    du formulaire dynamique (dans l'ordre du schéma).
    """
    field_keys = [field["key"] for field in form_schema or []]
    header = [
        "user_id",
        "email",
        "nom_affiche",
        "roles_evenement",
        "statut_inscription",
        "montant_du_eur",
        "montant_paye_eur",
        "date_inscription",
        *field_keys,
    ]
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow(
            [
                _csv_cell(row["user_id"]),
                _csv_cell(row["email"]),
                _csv_cell(row["nom_affiche"]),
                _csv_cell(row["roles_evenement"]),
                _csv_cell(row["statut_inscription"]),
                _csv_cell(row["montant_du_eur"]),
                _csv_cell(row["montant_paye_eur"]),
                _csv_cell(row["date_inscription"]),
                *[_csv_cell((row["form_answers"] or {}).get(key, "")) for key in field_keys],
            ]
        )
    return buffer.getvalue()
