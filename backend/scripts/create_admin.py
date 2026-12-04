"""Create the FIRST admin from the terminal — there is no admin signup on the website, on purpose.

    python -m scripts.create_admin --name "محمد واصف" --phone 01012345678

The password is typed twice (hidden) and must pass the normal rule. The admin chose it, so no forced change.
Every other staff account is created from the team dashboard ("الموظفين"), with a temporary password.
Admins sign in with their mobile number, like every staff member.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
import uuid

from daleel.api.container import Container, build_container
from daleel.auth.passwords import check_strength
from daleel.core.config import get_settings
from daleel.core.errors import DaleelError
from daleel.core.logging import configure_logging
from daleel.domain.enums import StaffRole


async def create_admin(container: Container, name: str, phone: str, password: str) -> uuid.UUID:
    staff_id, _ = await container.staff.create(name, phone, StaffRole.ADMIN, created_by=None, password=password)
    return staff_id


def ask_password() -> str:
    while True:
        first = getpass.getpass("الباسورد (مش هيظهر وإنت بتكتب): ")
        try:
            check_strength(first)
        except DaleelError as exc:
            print(f"❌ {exc.message_ar}")
            continue
        if getpass.getpass("اكتبه تاني: ") == first:
            return first
        print("❌ الباسوردين مش زي بعض، جرّب تاني.")


async def main(name: str, phone: str) -> int:
    settings = get_settings()
    configure_logging(settings)
    password = ask_password()
    container = build_container(settings)
    try:
        staff_id = await create_admin(container, name, phone, password)
    except DaleelError as exc:
        print(f"❌ {exc.message_ar}")
        return 1
    finally:
        await container.close()
    print(f"✅ اتعمل حساب الأدمن ({staff_id}). ادخل من لوحة الفريق برقم الموبايل والباسورد.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", required=True)
    parser.add_argument("--phone", required=True)
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.name, args.phone)))
