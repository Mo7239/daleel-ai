"""Put a mobile number on an existing account (accounts made before the number became required at sign-up).

    python -m scripts.set_phone --email you@example.com --phone 01012345678

The number is saved as typed by a person on the account page would be: normalized (+20...), NOT verified (SMS
verification comes later), so it is for the sales team to call — it can't be used to log in yet. Running it again
with the same number changes nothing.
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import select

from daleel.auth.contacts import normalize_email, normalize_phone
from daleel.core.config import get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.db.models import Customer
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork


async def set_phone(db: Database, email: str, phone: str) -> str:
    """Input: the account's email and the number as typed. Output: what happened, in Arabic (for the operator)."""
    email, phone = normalize_email(email), normalize_phone(phone)
    async with UnitOfWork(db) as uow:
        customer = await uow.session.scalar(select(Customer).where(
            Customer.email == email, Customer.is_guest.is_(False), Customer.deleted_at.is_(None)))
        if customer is None:
            return f"مفيش حساب بالإيميل {email}."
        before = customer.phone_e164
        if before == phone:
            return f"الرقم {phone} موجود على حساب {customer.first_name} أصلًا."
        customer.phone_e164, customer.phone_verified_at = phone, None
        await uow.commit()
    was = f" (كان {before})" if before else " (ماكانش عليه رقم)"
    return f"تمام: حساب {customer.first_name} بقى عليه الرقم {phone}{was}. الرقم مش متأكد لسه (SMS بعدين)."


async def main(email: str, phone: str) -> int:
    settings = get_settings()
    configure_logging(settings)
    db = Database(settings.db)
    try:
        print(await set_phone(db, email, phone))
    except DaleelError as exc:
        print(exc.for_operator())
        return 1
    finally:
        await db.dispose()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email", required=True)
    parser.add_argument("--phone", required=True)
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.email, args.phone)))
