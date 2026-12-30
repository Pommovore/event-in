"""Remplissage de la base avec des données de démonstration réalistes (tests d'interface/charge).

Usage local :   `uv run python -m event_in.seed [--users 1000] [--events 10] [--seed 42]`
En conteneur :  `podman exec <backend> python -m event_in.seed`

Le script est idempotent (les enregistrements existants du domaine `@seed.event-in.local`
sont réutilisés) et refuse de tourner sur `APP_ENV=production` sans `--force`.
Le plan de données est déterministe (tirages RNG indépendants de l'état de la base),
puis appliqué en sautant ce qui existe déjà — deux exécutions successives ne créent
jamais de doublons ni de conflit sur les contraintes UNIQUE.
"""

import argparse
import asyncio
import random
import unicodedata
import uuid as uuid_module
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from event_in.config import get_settings
from event_in.database import build_engine, build_session_factory
from event_in.models.events import Event, EventPricingTier, EventUserRole
from event_in.models.payments import Payment
from event_in.models.registrations import Registration
from event_in.models.user import User, UserIdentity

SEED_EMAIL_DOMAIN = "@seed.event-in.local"

# Utilisateur dédié de recette : identité non vérifiée à la pré-création, pour
# tester la bascule `invited-attendee` -> `attendee` lors de sa connexion par lien magique.
JACQUES_EMAIL = "jchodorowski@yahoo.fr"
JACQUES_DISPLAY_NAME = "Jacques Chodorowski"
# Rôles de Jacques sur les 7 premiers événements seed (index d'événement -> rôle).
JACQUES_EVENT_ROLES = [
    "event-admin",  # 1er (privé, créateur) -> « Mes événements privés »
    "event-admin",  # 2e (public)
    "crew",
    "volunteer",
    "attendee",
    "attendee",
    "invited-attendee",  # 7e : invitation en attente de bascule
]

# Tailles d'inscrits imposées : du plus petit (6) au plus grand (200) pour 10 événements.
DEFAULT_SIZES = [6, 12, 18, 25, 40, 55, 80, 110, 150, 200]

FIRST_NAMES = [
    "Camille",
    "Léa",
    "Manon",
    "Chloé",
    "Emma",
    "Sarah",
    "Mathilde",
    "Laura",
    "Julie",
    "Marion",
    "Lucie",
    "Pauline",
    "Élodie",
    "Sophie",
    "Caroline",
    "Nathalie",
    "Isabelle",
    "Céline",
    "Aurélie",
    "Sandrine",
    "Thomas",
    "Nicolas",
    "Julien",
    "Maxime",
    "Alexandre",
    "Antoine",
    "Pierre",
    "Alexis",
    "Guillaume",
    "Romain",
    "Lucas",
    "Hugo",
    "Nathan",
    "Benjamin",
    "Valentin",
    "Florian",
    "Mathieu",
    "Cédric",
    "Arnaud",
    "Rémi",
]
LAST_NAMES = [
    "Martin",
    "Bernard",
    "Dubois",
    "Thomas",
    "Robert",
    "Richard",
    "Petit",
    "Durand",
    "Leroy",
    "Moreau",
    "Simon",
    "Laurent",
    "Lefebvre",
    "Michel",
    "Garcia",
    "David",
    "Bertrand",
    "Roux",
    "Vincent",
    "Fournier",
    "Morel",
    "Girard",
    "André",
    "Lefèvre",
    "Mercier",
    "Dupont",
    "Lambert",
    "Bonnet",
    "François",
    "Martinez",
    "Legrand",
    "Garnier",
    "Faure",
    "Rousseau",
    "Blanc",
    "Guérin",
    "Muller",
    "Henry",
    "Roussel",
    "Nicolas",
]

EVENT_TITLES = [
    "Repas solidaire du printemps",
    "Concert de jazz à la salle des fêtes",
    "Nettoyage de la plage",
    "Forum des associations",
    "Tournoi de belote",
    "Marché bio du village",
    "Atelier cuisine végétarienne",
    "Randonnée des trois cols",
    "Bal populaire",
    "Conférence sur la biodiversité",
    "Atelier réparation vélo",
    "Vide-grenier de l'école",
    "Soirée jeux de société",
    "Course caritative 5 km",
    "Goûter de fin d'année",
]

EVENT_DESCRIPTIONS = [
    "Venez nombreux partager un moment convivial ; inscriptions ouvertes à toutes et tous.",
    "Organisé par l'association avec le soutien de la mairie. Buvette et restauration sur place.",
    "Prévoyez de bonnes chaussures et de l'eau ; matériel fourni par les organisateurs.",
    "Entrée libre pour les accompagnants. Les places sont limitées, inscription obligatoire.",
]

# Modèles de formulaires dynamiques (les réponses générées seront conformes au schéma).
FORM_SCHEMAS: list[list[dict]] = [
    [
        {"key": "nom", "label": "Nom", "type": "text", "required": True, "options": []},
        {
            "key": "telephone",
            "label": "Téléphone",
            "type": "text",
            "required": False,
            "options": [],
        },
        {
            "key": "regime",
            "label": "Régime alimentaire",
            "type": "select",
            "required": False,
            "options": ["Omnivore", "Végétarien", "Végan", "Sans gluten"],
        },
    ],
    [
        {"key": "nom", "label": "Nom", "type": "text", "required": True, "options": []},
        {
            "key": "email_contact",
            "label": "Email de contact",
            "type": "email",
            "required": False,
            "options": [],
        },
        {
            "key": "activite",
            "label": "Activité souhaitée",
            "type": "select",
            "required": True,
            "options": ["Matin", "Après-midi", "Journée complète"],
        },
        {
            "key": "remarques",
            "label": "Remarques",
            "type": "textarea",
            "required": False,
            "options": [],
        },
    ],
    [
        {"key": "nom", "label": "Nom", "type": "text", "required": True, "options": []},
        {
            "key": "covoiturage",
            "label": "Je peux proposer des places de covoiturage",
            "type": "checkbox",
            "required": False,
            "options": [],
        },
        {
            "key": "nb_places",
            "label": "Nombre de places covoiturage",
            "type": "number",
            "required": False,
            "options": [],
        },
    ],
    [
        {"key": "nom", "label": "Nom", "type": "text", "required": True, "options": []},
        {
            "key": "naissance",
            "label": "Date de naissance",
            "type": "date",
            "required": False,
            "options": [],
        },
        {
            "key": "niveau",
            "label": "Niveau",
            "type": "select",
            "required": False,
            "options": ["Débutant", "Intermédiaire", "Confirmé"],
        },
        {
            "key": "charte",
            "label": "J'accepte la charte de l'événement",
            "type": "checkbox",
            "required": True,
            "options": [],
        },
    ],
]

THEMES: list[dict] = [
    {"primary_color": "#10b981", "bg_color": "#0f172a", "text_color": "#e2e8f0"},
    {"primary_color": "#1d3f72", "bg_color": "#f4f6f9", "text_color": "#16233a"},
    {"primary_color": "#7c3aed", "bg_color": "#faf5ff", "text_color": "#2e1065"},
    {"primary_color": "#b91c1c", "bg_color": "#fef2f2", "text_color": "#450a0a"},
    {"primary_color": "#0369a1", "bg_color": "#f0f9ff", "text_color": "#082f49"},
]

TIER_SETS: list[list[tuple[str, int]]] = [
    [("Gratuit", 0)],
    [("Tarif réduit", 800), ("Tarif normal", 1500)],
    [("Adhérent", 500), ("Non-adhérent", 1000)],
    [("Enfant", 300), ("Adulte", 900), ("Famille", 2000)],
]

# Répartition des statuts d'inscription (poids relatifs).
STATUS_WEIGHTS = [
    ("confirmed", 68),
    ("pending_payment", 10),
    ("pending_validation", 8),
    ("invited", 8),
    ("rejected", 6),
]


def _slug(value: str) -> str:
    """Minuscule, sans accents ni espaces (pour les emails et slugs de seed)."""
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return "".join(char if char.isalnum() else "-" for char in normalized.lower()).strip("-")


def _answer_for(field: dict, rng: random.Random, email: str, display_name: str) -> object:
    """Réponse réaliste pour un champ donné, conforme à son type."""
    field_type = field["type"]
    if field_type == "text":
        return display_name if field["key"] == "nom" else f"{rng.randint(1, 20)} rue des Lilas"
    if field_type == "textarea":
        return rng.choice(
            ["Aucune remarque particulière.", "Merci de prévenir pour les allergies.", ""]
        )
    if field_type == "number":
        return str(rng.randint(1, 4))
    if field_type == "email":
        return email
    if field_type == "date":
        return (datetime.now(UTC) - timedelta(days=rng.randint(6000, 20000))).strftime("%Y-%m-%d")
    if field_type == "checkbox":
        return rng.random() < 0.5
    if field_type == "select":
        return rng.choice(field["options"])
    return ""


def _pick_status(rng: random.Random) -> str:
    total = sum(weight for _, weight in STATUS_WEIGHTS)
    draw = rng.randint(1, total)
    cumulative = 0
    for status, weight in STATUS_WEIGHTS:
        cumulative += weight
        if draw <= cumulative:
            return status
    return "confirmed"


async def _insert_chunked(session: AsyncSession, model, rows: list[dict], chunk: int = 500) -> None:
    """Insertion par lots (executemany) pour rester rapide sur de gros volumes."""
    if not rows:
        return
    statement = insert(model)
    for start in range(0, len(rows), chunk):
        await session.execute(statement, rows[start : start + chunk])


def _build_plan(users: int, events: int, rng_seed: int) -> dict:
    """Plan déterministe : tous les tirages RNG sont faits ici, indépendamment de la base."""
    rng = random.Random(rng_seed)
    now = datetime.now(UTC)

    user_plan = []
    for index in range(users):
        first = rng.choice(FIRST_NAMES)
        last = rng.choice(LAST_NAMES)
        verified_at = now - timedelta(days=rng.randint(1, 365))
        email = f"{_slug(first)}.{_slug(last)}.{index}{SEED_EMAIL_DOMAIN}"
        user_plan.append(
            {"email": email, "display_name": f"{first} {last}", "verified_at": verified_at}
        )

    # Utilisateur dédié de recette (en plus des générés) : identité non vérifiée,
    # rôle `user` forcé ; s'il existe déjà en base, il est réutilisé sans écrasement.
    user_plan.append(
        {
            "email": JACQUES_EMAIL,
            "display_name": JACQUES_DISPLAY_NAME,
            "verified_at": None,
            "force_role": "user",
        }
    )
    jacques_index = len(user_plan) - 1

    if events == len(DEFAULT_SIZES):
        sizes = list(DEFAULT_SIZES)
    else:
        sizes = sorted(rng.randint(6, 200) for _ in range(events))
        if sizes:
            sizes[0], sizes[-1] = 6, 200
    public_count = round(events * 0.7)  # 7 publics / 3 privés pour 10 événements

    event_plan = []
    for index in range(events):
        starts = now + timedelta(days=rng.randint(7, 180), hours=rng.randint(8, 20))
        event_plan.append(
            {
                "slug": f"seed-{_slug(EVENT_TITLES[index % len(EVENT_TITLES)])}-{index + 1}",
                "title": EVENT_TITLES[index % len(EVENT_TITLES)],
                "description": rng.choice(EVENT_DESCRIPTIONS),
                "starts_at": starts,
                "ends_at": starts + timedelta(hours=rng.choice([2, 3, 6])),
                # Le 1er événement est privé (Jacques y est organisateur) ; on
                # conserve 7 publics / 3 privés pour 10 événements.
                "visibility": "private" if index == 0 or index >= public_count + 1 else "public",
                "manual_validation_only": rng.random() < 0.25,
                "form_schema": FORM_SCHEMAS[index % len(FORM_SCHEMAS)],
                "theme_config": THEMES[index % len(THEMES)],
                "tier_set": TIER_SETS[index % len(TIER_SETS)],
                "size": sizes[index] if index < len(sizes) else 10,
            }
        )

    # Inscriptions : tirages faits pour CHAQUE couple événement/inscrit du plan,
    # même si le couple existe déjà en base (le plan reste identique d'une exécution à l'autre).
    # Jacques est exclu des tirages aléatoires : ses inscriptions sont explicites (ci-dessous)
    # et occupent une place dans la taille de l'événement (les tailles restent 6..200).
    registration_plan = []
    attendee_pool = len(user_plan) - 1
    jacques_events = min(len(JACQUES_EVENT_ROLES), events)
    for event_index, spec in enumerate(event_plan):
        sample_size = spec["size"] - 1 if event_index < jacques_events else spec["size"]
        attendee_indexes = rng.sample(range(attendee_pool), min(sample_size, attendee_pool))
        for attendee_index in attendee_indexes:
            status = _pick_status(rng)
            tier_index = rng.randrange(len(spec["tier_set"])) if spec["tier_set"] else None
            paid_roll = rng.random()
            downgrade_roll = rng.random()
            role_roll = rng.random()
            decided_roll = rng.random()
            answers = {}
            for field in spec["form_schema"]:
                answers[field["key"]] = _answer_for(
                    field,
                    rng,
                    user_plan[attendee_index]["email"],
                    user_plan[attendee_index]["display_name"],
                )
            registration_plan.append(
                {
                    "event_index": event_index,
                    "attendee_index": attendee_index,
                    "status": status,
                    "tier_index": tier_index,
                    "paid_roll": paid_roll,
                    "downgrade_roll": downgrade_roll,
                    "role_roll": role_roll,
                    "decided_roll": decided_roll,
                    "answers": answers,
                }
            )

    # Jacques : inscriptions explicites sur les 7 premiers événements, rôles fixes
    # (cf. JACQUES_EVENT_ROLES) ; invité sur le 7e pour tester la bascule à la connexion.
    for event_index, fixed_role in enumerate(JACQUES_EVENT_ROLES[:events]):
        spec = event_plan[event_index]
        answers = {
            field["key"]: _answer_for(field, rng, JACQUES_EMAIL, JACQUES_DISPLAY_NAME)
            for field in spec["form_schema"]
        }
        registration_plan.append(
            {
                "event_index": event_index,
                "attendee_index": jacques_index,
                "status": "invited" if fixed_role == "invited-attendee" else "confirmed",
                "fixed_role": fixed_role,
                "tier_index": 0,
                "paid_roll": 0.1,
                "downgrade_roll": 0.0,
                "role_roll": 0.0,
                "decided_roll": 0.0,
                "answers": answers,
            }
        )
    return {
        "users": user_plan,
        "events": event_plan,
        "registrations": registration_plan,
        "jacques_index": jacques_index,
    }


async def run_seed(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    users: int = 1000,
    events: int = 10,
    rng_seed: int = 42,
) -> dict[str, int]:
    """Applique le plan déterministe en sautant l'existant (idempotent) ; retourne les stats."""
    plan = _build_plan(users, events, rng_seed)
    jacques_index = plan["jacques_index"]
    stats: dict[str, int] = {}

    def creator_index(event_index: int) -> int:
        """Créateur d'un événement seed : Jacques sur le 1er (privé), plan fixe sinon."""
        return jacques_index if event_index == 0 else (event_index * 37) % users

    async with session_factory() as session:
        # --- Utilisateurs -------------------------------------------------------
        existing_by_email = dict(
            (
                await session.execute(
                    select(UserIdentity.identifier, UserIdentity.user_id).where(
                        UserIdentity.channel == "email",
                        or_(
                            UserIdentity.identifier.like(f"%{SEED_EMAIL_DOMAIN}"),
                            UserIdentity.identifier == JACQUES_EMAIL,
                        ),
                    )
                )
            ).all()
        )
        has_super_admin = (
            await session.execute(
                select(func.count()).select_from(User).where(User.global_role == "super-admin")
            )
        ).scalar_one() > 0

        new_users: list[dict] = []
        new_identities: list[dict] = []
        user_ids: list[uuid_module.UUID] = []
        for index, entry in enumerate(plan["users"]):
            if entry["email"] in existing_by_email:
                user_ids.append(existing_by_email[entry["email"]])
                continue
            user_id = uuid_module.uuid4()
            forced_role = entry.get("force_role")
            if forced_role:
                role = forced_role  # utilisateur dédié (Jacques) : rôle fixe, jamais admin
            else:
                role = "user"
                if not has_super_admin and index == 0:
                    role = "super-admin"  # premier utilisateur d'une base vide
                elif index % 33 == 5:
                    role = "admin"  # quelques administrateurs, majorité de `user`
            new_users.append(
                {"id": user_id, "global_role": role, "display_name": entry["display_name"]}
            )
            new_identities.append(
                {
                    "id": uuid_module.uuid4(),
                    "user_id": user_id,
                    "channel": "email",
                    "identifier": entry["email"],
                    "verified_at": entry["verified_at"],
                }
            )
            user_ids.append(user_id)
        await _insert_chunked(session, User, new_users)
        await _insert_chunked(session, UserIdentity, new_identities)
        stats["users_created"] = len(new_users)
        stats["users_total"] = len(user_ids)

        # --- Événements et paliers ----------------------------------------------
        slugs = [spec["slug"] for spec in plan["events"]]
        event_ids_by_slug = {
            slug: event_id
            for event_id, slug in (
                await session.execute(select(Event.id, Event.slug).where(Event.slug.in_(slugs)))
            ).all()
        }
        new_events: list[dict] = []
        for index, spec in enumerate(plan["events"]):
            if spec["slug"] in event_ids_by_slug:
                continue
            event_id = uuid_module.uuid4()
            event_ids_by_slug[spec["slug"]] = event_id
            new_events.append(
                {
                    "id": event_id,
                    "slug": spec["slug"],
                    "title": spec["title"],
                    "description": spec["description"],
                    "starts_at": spec["starts_at"],
                    "ends_at": spec["ends_at"],
                    "visibility": spec["visibility"],
                    "status": "published",
                    "created_by": user_ids[creator_index(index)],
                    "approved_by": user_ids[(index * 37 + 1) % len(user_ids)],
                    "manual_validation_only": spec["manual_validation_only"],
                    "form_schema": spec["form_schema"],
                    "theme_config": spec["theme_config"],
                }
            )
        await _insert_chunked(session, Event, new_events)

        tiers_by_event: dict[uuid_module.UUID, list[dict]] = {}
        new_tiers: list[dict] = []
        for spec in plan["events"]:
            event_id = event_ids_by_slug[spec["slug"]]
            existing_tiers = (
                await session.execute(
                    select(EventPricingTier.id, EventPricingTier.price_cents).where(
                        EventPricingTier.event_id == event_id
                    )
                )
            ).all()
            if existing_tiers:
                tiers_by_event[event_id] = [
                    {"id": tier_id, "price_cents": price} for tier_id, price in existing_tiers
                ]
                continue
            created: list[dict] = []
            for order, (name, price) in enumerate(spec["tier_set"]):
                tier_id = uuid_module.uuid4()
                new_tiers.append(
                    {
                        "id": tier_id,
                        "event_id": event_id,
                        "name": name,
                        "description": None,
                        "price_cents": price,
                        "is_active": True,
                        "sort_order": order,
                    }
                )
                created.append({"id": tier_id, "price_cents": price})
            tiers_by_event[event_id] = created
        await _insert_chunked(session, EventPricingTier, new_tiers)
        stats["events_created"] = len(new_events)
        stats["events_total"] = len(event_ids_by_slug)

        # --- Inscriptions, paiements et rôles ------------------------------------
        existing_pairs = {
            (event_id, user_id)
            for event_id, user_id in (
                await session.execute(select(Registration.event_id, Registration.user_id))
            ).all()
        }
        # Le compteur reprend au-delà de l'existant : les identifiants HelloAsso
        # (contraintes UNIQUE) ne peuvent jamais entrer en conflit au relancement.
        payment_counter = (
            await session.execute(
                select(func.count())
                .select_from(Payment)
                .where(Payment.helloasso_order_id.like("seed-order-%"))
            )
        ).scalar_one()

        new_registrations: list[dict] = []
        new_payments: list[dict] = []
        new_roles: list[dict] = []
        for entry in plan["registrations"]:
            spec = plan["events"][entry["event_index"]]
            event_id = event_ids_by_slug[spec["slug"]]
            attendee = user_ids[entry["attendee_index"]]
            if (event_id, attendee) in existing_pairs:
                continue
            existing_pairs.add((event_id, attendee))

            status = entry["status"]
            tier = (
                tiers_by_event[event_id][entry["tier_index"] % len(tiers_by_event[event_id])]
                if tiers_by_event[event_id] and entry["tier_index"] is not None
                else None
            )
            due = tier["price_cents"] if tier else 0
            paid = 0
            if status == "confirmed" and due > 0:
                if entry["paid_roll"] < 0.85:
                    paid = due
                elif entry["downgrade_roll"] < 0.5:
                    status = "pending_payment"
            if status == "invited":
                paid = 0

            registration_id = uuid_module.uuid4()
            new_registrations.append(
                {
                    "id": registration_id,
                    "event_id": event_id,
                    "user_id": attendee,
                    "pricing_tier_id": tier["id"] if tier and due > 0 else None,
                    "status": status,
                    "form_answers": entry["answers"],
                    "amount_due_cents": due,
                    "amount_paid_cents": paid,
                    "decided_by": user_ids[int(entry["decided_roll"] * (len(user_ids) - 1))]
                    if status in ("rejected", "pending_validation")
                    else None,
                }
            )
            # Paiement `authorized` pour les inscriptions payées.
            if paid > 0:
                payment_counter += 1
                new_payments.append(
                    {
                        "id": uuid_module.uuid4(),
                        "registration_id": registration_id,
                        "provider": "helloasso",
                        "helloasso_checkout_id": f"seed-checkout-{payment_counter}",
                        "helloasso_order_id": f"seed-order-{payment_counter}",
                        "helloasso_payment_id": f"seed-payment-{payment_counter}",
                        "amount_cents": paid,
                        "status": "authorized",
                        "raw_payload": {"seed": True, "state": "Authorized"},
                    }
                )
            # Rôles : rôle fixe imposé (Jacques), sinon confirmé -> attendee (parfois
            # crew/volunteer), invité -> invited-*.
            fixed_role = entry.get("fixed_role")
            if fixed_role:
                new_roles.append(
                    {
                        "event_id": event_id,
                        "user_id": attendee,
                        "role": fixed_role,
                        "assigned_by": None,
                    }
                )
            elif status == "confirmed":
                role = "attendee"
                if entry["role_roll"] > 0.95:
                    role = "volunteer"
                elif entry["role_roll"] > 0.85:
                    role = "crew"
                new_roles.append(
                    {"event_id": event_id, "user_id": attendee, "role": role, "assigned_by": None}
                )
            elif status == "invited":
                new_roles.append(
                    {
                        "event_id": event_id,
                        "user_id": attendee,
                        "role": "invited-attendee",
                        "assigned_by": None,
                    }
                )
        await _insert_chunked(session, Registration, new_registrations)
        await _insert_chunked(session, Payment, new_payments)

        # Rôles event-admin des créateurs + dédoublonnage des rôles d'inscrits.
        existing_role_keys = {
            (event_id, user_id, role)
            for event_id, user_id, role in (
                await session.execute(
                    select(EventUserRole.event_id, EventUserRole.user_id, EventUserRole.role)
                )
            ).all()
        }
        creator_roles: list[dict] = []
        for index, spec in enumerate(plan["events"]):
            event_id = event_ids_by_slug[spec["slug"]]
            creator = user_ids[creator_index(index)]
            key = (event_id, creator, "event-admin")
            if key not in existing_role_keys:
                existing_role_keys.add(key)
                creator_roles.append(
                    {
                        "event_id": event_id,
                        "user_id": creator,
                        "role": "event-admin",
                        "assigned_by": None,
                    }
                )
        deduped_roles: list[dict] = []
        for role_row in new_roles:
            key = (role_row["event_id"], role_row["user_id"], role_row["role"])
            if key in existing_role_keys:
                continue
            existing_role_keys.add(key)
            deduped_roles.append(role_row)
        await _insert_chunked(session, EventUserRole, deduped_roles + creator_roles)

        await session.commit()

    stats["registrations_created"] = len(new_registrations)
    stats["payments_created"] = len(new_payments)
    return stats


def main() -> None:
    """Point d'entrée CLI : `python -m event_in.seed`."""
    parser = argparse.ArgumentParser(
        prog="python -m event_in.seed",
        description="Remplit la base avec des données de démonstration (idempotent).",
    )
    parser.add_argument(
        "--users", type=int, default=1000, help="Nombre d'utilisateurs seed (défaut : 1000)"
    )
    parser.add_argument(
        "--events", type=int, default=10, help="Nombre d'événements seed (défaut : 10)"
    )
    parser.add_argument(
        "--seed", type=int, default=42, help="Graine aléatoire, pour reproductibilité (défaut : 42)"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Autoriser l'exécution même si APP_ENV=production",
    )
    args = parser.parse_args()

    settings = get_settings()
    if settings.app_env == "production" and not args.force:
        raise SystemExit(
            "Refus d'exécuter le seed en production (APP_ENV=production). "
            "Utilisez --force pour confirmer."
        )

    async def _run() -> dict[str, int]:
        engine = build_engine()
        try:
            return await run_seed(
                build_session_factory(engine),
                users=args.users,
                events=args.events,
                rng_seed=args.seed,
            )
        finally:
            await engine.dispose()

    stats = asyncio.run(_run())
    print(
        "Seed terminé : "
        f"{stats['users_total']} utilisateurs ({stats['users_created']} créés), "
        f"{stats['events_total']} événements ({stats['events_created']} créés), "
        f"{stats['registrations_created']} inscriptions, "
        f"{stats['payments_created']} paiements."
    )


if __name__ == "__main__":
    main()
