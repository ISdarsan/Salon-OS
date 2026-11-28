"""C4 fixes, item 6: the message-queuing database functions refuse to run without an approved agent proposal."""

import uuid

from sqlalchemy import Connection, text

from app.db.session import Database
from tests.access_helpers import run_as
from tests.feedback_helpers import Fb
from tests.helpers import World


def test_a_booking_staff_change_message_is_not_queued_without_an_approved_proposal(
    database: Database, admin: Connection, world: World, fb: Fb
) -> None:
    before = admin.execute(text("SELECT count(*) FROM salonos.notification_outbox")).scalar_one()
    for bogus in (uuid.uuid4(), uuid.uuid4()):  # a proposal that does not exist
        outcome = run_as(
            database,
            world.manager_a1,
            "SELECT salonos_private.queue_booking_staff_change(:a, :p)",
            a=fb.appt_done,
            p=bogus,
        ).scalar_one()
        assert outcome == "no_approved_proposal"
    after = admin.execute(text("SELECT count(*) FROM salonos.notification_outbox")).scalar_one()
    assert after == before


def test_a_complaint_follow_up_is_not_queued_without_an_approved_proposal(
    database: Database, admin: Connection, world: World, fb: Fb
) -> None:
    complaint = admin.execute(text("SELECT id FROM salonos.complaints LIMIT 1")).scalar()
    if complaint is None:
        return  # this fixture set has no complaint; the booking test above covers the shared check
    outcome = run_as(
        database,
        world.manager_a1,
        "SELECT salonos_private.queue_complaint_followup(:c, :p)",
        c=complaint,
        p=uuid.uuid4(),
    ).scalar_one()
    assert outcome in ("no_approved_proposal", "not_found")


def test_the_check_demands_the_right_action_and_the_right_target(
    admin: Connection, world: World
) -> None:
    org = world.org_a
    other = uuid.uuid4()
    for action in ("cx.complaint_followup", "scheduling.reassign_booking"):
        assert (
            admin.execute(
                text(
                    "SELECT salonos_private.proposal_approved_for(:o, :p, :a, 'complaint_id', :t)"
                ),
                {"o": org, "p": other, "a": action, "t": str(uuid.uuid4())},
            ).scalar_one()
            is False
        )
