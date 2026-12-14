"""The audit log: who changed which address, through the API or the admin.

Each write calls these inside its own transaction, so a change and its row commit or roll back together. A refused
call leaves no row. Every write first locks the rows of the domains it touches (lock_domains), so writers to one
domain take turns and a snapshot can't miss a row another writer is adding.

Not covered: SQL run on the database by hand, `import_valiases`, and changes to this app's own accounts and
permissions.
"""

import re
from dataclasses import dataclass

from ninja.errors import HttpError

from dpdapi.models import Alias, AuditEvent, Domain, StalwartMailbox, User

# A client acting for a person names them in this header: mailadmin and Galtinn send the username of whoever is
# logged in to them. Kept only from API users with the permission, and stored as a claim.
ACTOR_HEADER = "X-Acting-User"
ACTOR_PERMISSION = "dpdapi.claim_actor"
ACTOR = re.compile(r"[A-Za-z0-9._@+-]{1,150}")

KIND = {Alias: "alias", Domain: "domain", User: "dovecot_user", StalwartMailbox: "mark"}

# A key snapshot() adds only to see whether a dovecot password changed. Never stored.
HIDDEN = "_hidden"


@dataclass(frozen=True)
class Context:
    user: str
    actor: str
    via: str


def api_context(request) -> Context:
    """Who is making an API request. Refuses a malformed claimed actor before anything is written."""
    claimed = request.headers.get(ACTOR_HEADER, "").strip()
    actor = ""
    if claimed and request.auth.has_perm(ACTOR_PERMISSION):
        if not ACTOR.fullmatch(claimed):
            raise HttpError(400, f"{ACTOR_HEADER} must be 1 to 150 letters, digits or ._@+-")
        actor = claimed
    return Context(user=request.auth.get_username(), actor=actor, via="api")


def admin_context(request) -> Context:
    return Context(user=request.user.get_username(), actor="", via="admin")


def snapshot(obj) -> dict:
    """The row as the log shows it, with domains by name."""
    match obj:
        case Alias():
            return {
                "source": obj.source,
                "destination": obj.destination,
                "domain": obj.domain.name,
                "active": obj.active,
            }
        case Domain():
            return {"name": obj.name}
        case User():
            return {"email": obj.email, "domain": obj.domain.name, HIDDEN: obj.password}
        case StalwartMailbox():
            return {"email": obj.email, "domain": obj.domain.name}
    raise TypeError(type(obj))


def public(snap: dict) -> dict:
    return {k: v for k, v in snap.items() if k != HIDDEN}


def lock_domains(domain_ids):
    """Lock the domains' rows until the transaction ends, in one order so two writers can't deadlock."""
    list(Domain.objects.select_for_update().filter(pk__in=set(domain_ids)).order_by("pk").values_list("pk"))


def addresses(obj) -> tuple[str, str]:
    if isinstance(obj, Alias):
        return obj.source, obj.destination
    if isinstance(obj, Domain):
        return obj.name, ""
    return obj.email, ""


def record(ctx: Context, event: str, source: str, destination: str = "", data: dict | None = None):
    AuditEvent.objects.create(
        user=ctx.user,
        actor=ctx.actor,
        via=ctx.via,
        event=event,
        source=source,
        destination=destination,
        data=data or {},
    )


def created(ctx: Context, obj, **extra):
    record(ctx, f"{KIND[type(obj)]}.created", *addresses(obj), {"after": public(snapshot(obj)), **extra})


def changed(ctx: Context, before: dict, obj):
    """Record obj's change from before, a snapshot taken before it was saved. Nothing when nothing changed."""
    after = snapshot(obj)
    if before == after:
        return
    data = {"before": public(before), "after": public(after)}
    if before.get(HIDDEN) != after.get(HIDDEN):
        data["password_changed"] = True
    record(ctx, f"{KIND[type(obj)]}.changed", *addresses(obj), data)


def deleted(ctx: Context, obj):
    """Record obj's deletion, before it happens. A domain's takes its aliases and dovecot users with it."""
    if isinstance(obj, Domain):
        for row in [*obj.alias_set.select_related("domain"), *obj.user_set.select_related("domain")]:
            record(
                ctx,
                f"{KIND[type(row)]}.deleted",
                *addresses(row),
                {"before": public(snapshot(row)), "with_domain": obj.name},
            )
    record(ctx, f"{KIND[type(obj)]}.deleted", *addresses(obj), {"before": public(snapshot(obj))})
