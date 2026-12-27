"""Temporary holds on items, stored in Redis.

Plain-English model: a hold is a sticky note on the item saying "reserved for user 5,
expires in 15 minutes". Redis deletes the note by itself when time runs out.

Why Redis instead of the database?
  * SET ... NX EX is ONE atomic command: "create this key only if it doesn't exist, with a
    timer". If 1,000 people click Reserve at the same instant, Redis processes those commands
    one at a time, so exactly one succeeds. No locks, no race.
  * Expiry is built in. There is no cleanup job to write or forget to run.

Why the Lua scripts?
  "Check the owner, then delete" written as two separate commands has a gap: between the
  check and the delete, the hold could expire and someone else could grab it, and we would
  delete THEIR hold. Redis runs a Lua script as one uninterruptible step, closing that gap.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.redis import redis_client
from app.models.item import Item
from app.models.user import User

# Delete the hold only if it still belongs to this user. Returns 1 if deleted, 0 otherwise.
_RELEASE_IF_OWNER = redis_client.register_script("""
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
""")

# Change the timer only if the hold still belongs to this user. Returns 1 if extended.
_EXTEND_IF_OWNER = redis_client.register_script("""
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('EXPIRE', KEYS[1], ARGV[2])
end
return 0
""")


def hold_key(item_id: int) -> str:
    return f"reservation:{item_id}"


def user_holds_key(user_id: int) -> str:
    return f"user_reservations:{user_id}"


@dataclass
class Hold:
    item_id: int
    user_id: int
    expires_in: int


class ReservationService:

    # ------------------------------------------------------------------ create
    def reserve_item(self, db: Session, item_id: int, user: User) -> Hold:
        item = db.get(Item, item_id)
        if item is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found.")
        if item.sold:
            raise HTTPException(status.HTTP_409_CONFLICT, "Item has already been sold.")
        if item.seller_id == user.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "You can't reserve your own item.")

        won = redis_client.set(hold_key(item_id), user.id, ex=settings.RESERVATION_TTL, nx=True)
        if not won:
            current = self.get_hold(item_id)
            if current and current.user_id == user.id:
                raise HTTPException(status.HTTP_409_CONFLICT, "You already have this item on hold.")
            raise HTTPException(status.HTTP_409_CONFLICT, "Someone else has this item on hold.")

        # Remember which items this user holds (for the "My holds" page). Entries whose hold
        # has expired are filtered out when read, so this set never lies.
        redis_client.sadd(user_holds_key(user.id), item_id)
        return Hold(item_id=item_id, user_id=user.id, expires_in=settings.RESERVATION_TTL)

    # ------------------------------------------------------------------ read
    def get_hold(self, item_id: int) -> Hold | None:
        pipe = redis_client.pipeline()
        pipe.get(hold_key(item_id))
        pipe.ttl(hold_key(item_id))
        owner, ttl = pipe.execute()
        if owner is None or ttl is None or ttl < 0:
            return None
        return Hold(item_id=item_id, user_id=int(owner), expires_in=int(ttl))

    def get_holds(self, item_ids: list[int]) -> dict[int, Hold]:
        """Look up many holds in one round trip (used for the marketplace page)."""
        if not item_ids:
            return {}
        pipe = redis_client.pipeline()
        for i in item_ids:
            pipe.get(hold_key(i))
            pipe.ttl(hold_key(i))
        res = pipe.execute()
        out = {}
        for n, i in enumerate(item_ids):
            owner, ttl = res[2 * n], res[2 * n + 1]
            if owner is not None and ttl is not None and ttl >= 0:
                out[i] = Hold(item_id=i, user_id=int(owner), expires_in=int(ttl))
        return out

    def holds_for_user(self, user_id: int) -> list[Hold]:
        ids = [int(i) for i in redis_client.smembers(user_holds_key(user_id))]
        holds = self.get_holds(ids)
        mine = [h for h in holds.values() if h.user_id == user_id]
        stale = set(ids) - {h.item_id for h in mine}
        if stale:  # tidy up entries for holds that expired or were taken over
            redis_client.srem(user_holds_key(user_id), *stale)
        return sorted(mine, key=lambda h: h.expires_in)

    # ------------------------------------------------------------------ change
    def release(self, item_id: int, user_id: int) -> bool:
        """Remove the hold if (and only if) it is still this user's. Safe to call any time."""
        redis_client.srem(user_holds_key(user_id), item_id)
        return bool(_RELEASE_IF_OWNER(keys=[hold_key(item_id)], args=[str(user_id)]))

    def extend(self, item_id: int, user_id: int, seconds: int) -> bool:
        return bool(_EXTEND_IF_OWNER(keys=[hold_key(item_id)], args=[str(user_id), seconds]))

    def cancel_reservation(self, item_id: int, user_id: int) -> None:
        hold = self.get_hold(item_id)
        if hold is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Reservation not found.")
        if hold.user_id != user_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You don't own this reservation.")
        if not self.release(item_id, user_id):
            # It expired or changed hands in the instant between our check and the delete.
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Reservation not found.")


reservation_service = ReservationService()
