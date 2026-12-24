"""Opt-in MySQL row-lock verification, using a disposable local database only."""
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from decimal import Decimal
from threading import Barrier, Event
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.engine import make_url
from sqlmodel import SQLModel, Session, create_engine, select
from app import models  # noqa: F401
from app.core.config import settings
from app.core.exceptions import ValidationException
from app.models.base import now_cn
from app.models.iam import User, OurEntity, OurEntityType, OurEntityStatus
from app.models.todo import TodoItem
from app.models.meeting import MeetingRecord, MeetingStatus
from app.models.beli import BeliProduct, BeliAccount, BeliLedger, BeliPolicy, WorkdayOverride
from app.services.beli import (account_for, create_order, queue_reward, approve_reward,
                               lock_todo, protect_reward_plan, reconcile_attendance)

pytestmark = pytest.mark.skipif(os.environ.get('PUNKRECORD_MYSQL_TESTS') != '1', reason='Opt-in local scratch MySQL only')


@pytest.fixture
def mysql_db():
    assert settings.DB_TYPE == 'mysql' and settings.DB_HOST in ('localhost', '127.0.0.1', '::1')
    assert settings.APP_ENV in ('development', 'dev', 'test')
    name = 'punkrecord_test_' + uuid4().hex
    admin = create_engine(settings.DATABASE_URL, isolation_level='AUTOCOMMIT', hide_parameters=True)
    engine = None
    created = False
    try:
        try:
            with admin.connect() as connection:
                connection.execute(text(f'CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci'))
                created = True
        except OperationalError as exc:
            if exc.orig.args[0] in (1044, 1045):
                pytest.skip('Local DB account cannot create a disposable database; concurrency not verified')
            raise
        engine = create_engine(make_url(settings.DATABASE_URL).set(database=name), hide_parameters=True)
        SQLModel.metadata.create_all(engine)
        with Session(engine) as session:
            boss = User(display_name='Boss'); session.add(boss); session.flush()
            employee = User(display_name='Employee', manager_user_id=boss.id, basic_salary=12000, beili_balance=1000)
            entity = OurEntity(name='Fixture', type=OurEntityType.COMPANY, status=OurEntityStatus.ACTIVE)
            session.add_all([employee, entity]); session.commit()
            ids = boss.id, employee.id, entity.id
        yield engine, ids
    finally:
        if engine: engine.dispose()
        if created:
            with admin.connect() as connection:
                connection.execute(text(f'DROP DATABASE IF EXISTS `{name}`'))
        admin.dispose()


def test_concurrent_redemption_cannot_oversell(mysql_db):
    engine, (boss_id, employee_id, _) = mysql_db
    with Session(engine) as session:
        item = BeliProduct(name='One', kind='physical', price=300, stock=1)
        session.add(item); session.commit(); product_id = item.id
        account_for(session, employee_id); session.commit()
    barrier = Barrier(2)
    def redeem(index):
        with Session(engine) as session:
            employee = session.get(User, employee_id)
            barrier.wait(timeout=10)
            try:
                row = create_order(session, employee, product_id, 1, f'request-{index}', 'pickup')
                session.commit()
                return 'created'
            except ValidationException:
                session.rollback()
                return 'rejected'
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(redeem, range(2)))
    assert sorted(outcomes) == ['created', 'rejected']
    with Session(engine) as session:
        assert session.get(BeliProduct, product_id).stock == 0
        assert account_for(session, employee_id)[1].frozen == 300


def test_concurrent_reward_credits_once(mysql_db):
    engine, (boss_id, employee_id, entity_id) = mysql_db
    with Session(engine) as session:
        todo = TodoItem(our_entity_id=entity_id, assignee_user_id=employee_id, creator_user_id=boss_id,
            title='Task', source_type='custom', source_id=str(uuid4()), action_type='do', status='done',
            due_at=now_cn() + timedelta(days=1), submitted_at=now_cn(), done_at=now_cn(), estimated_hours=Decimal('2'))
        session.add(todo); session.flush(); queue_reward(session, todo); session.commit(); todo_id = todo.id
    barrier = Barrier(2)
    def review(index):
        with Session(engine) as session:
            boss = session.get(User, boss_id)
            barrier.wait(timeout=10)
            row = approve_reward(session, todo_id, boss, {})
            session.commit()
            return row.id
    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(review, range(2)))
    assert ids[0] == ids[1]
    with Session(engine) as session:
        assert account_for(session, employee_id)[1].balance == 1060
        assert len(session.exec(select(BeliLedger).where(BeliLedger.kind == 'task_reward')).all()) == 1


def test_concurrent_zero_hours_and_reward_review_are_serialized(mysql_db):
    engine, (boss_id, employee_id, entity_id) = mysql_db
    with Session(engine) as session:
        todo = TodoItem(our_entity_id=entity_id, assignee_user_id=employee_id, creator_user_id=boss_id,
            title='Hours race', source_type='custom', source_id=str(uuid4()), action_type='do', status='done',
            due_at=now_cn() + timedelta(days=1), submitted_at=now_cn(), done_at=now_cn(), estimated_hours=Decimal('2'))
        session.add(todo); session.flush(); queue_reward(session, todo); session.commit(); todo_id = todo.id
    barrier = Barrier(2)
    def act(action):
        with Session(engine) as session:
            boss = session.get(User, boss_id)
            barrier.wait(timeout=10)
            try:
                if action == 'review':
                    approve_reward(session, todo_id, boss, {})
                else:
                    todo = lock_todo(session, todo_id)
                    protect_reward_plan(session, todo, {'estimated_hours': Decimal('0')})
                    todo.estimated_hours = Decimal('0'); session.add(todo)
                    queue_reward(session, todo, backfill=True)
                session.commit()
                return action
            except ValidationException:
                session.rollback()
                return 'blocked'
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(act, ['review', 'zero']))
    assert sorted(outcomes) in (['blocked', 'review'], ['blocked', 'zero'])
    with Session(engine) as session:
        todo = session.get(TodoItem, todo_id)
        entries = session.exec(select(BeliLedger).where(BeliLedger.kind == 'task_reward')).all()
        assert (todo.estimated_hours == 0 and not entries) or (todo.estimated_hours == 2 and len(entries) == 1)
        assert account_for(session, employee_id)[1].balance == (1000 if not entries else 1060)


def test_old_read_view_cannot_revert_new_summary_attendance(mysql_db):
    engine, (boss_id, employee_id, _) = mysql_db
    day = now_cn().date()
    with Session(engine) as session:
        session.add(BeliPolicy(starts_on=day))
        session.add(WorkdayOverride(day=day, is_workday=True, reason='Synthetic workday'))
        meeting = MeetingRecord(title='Synthetic morning', meeting_type='morning', meeting_date=day,
            created_by=boss_id, status=MeetingStatus.SUMMARIZED,
            attendance_snapshot={'day': str(day), 'present_user_ids': [], 'unmatched_names': []})
        session.add(meeting); session.commit(); meeting_id = meeting.id
    with Session(engine) as stale:
        stale.exec(select(MeetingRecord)).all()  # Establish the old consistent read view.
        with Session(engine) as writer:
            meeting = writer.get(MeetingRecord, meeting_id)
            meeting.attendance_snapshot = {'day': str(day), 'present_user_ids': [str(employee_id)], 'unmatched_names': []}
            writer.add(meeting); writer.commit()
        reconcile_attendance(stale, day)
        stale.commit()
    with Session(engine) as session:
        assert account_for(session, employee_id)[1].balance == 1000
        assert not session.exec(select(BeliLedger).where(BeliLedger.kind == 'attendance')).all()


def test_stage_contract_upgrade_preserves_data(mysql_db):
    from importlib import import_module
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect
    from sqlalchemy.dialects.mysql import LONGTEXT
    from sqlalchemy.exc import DataError
    from app.models.project import Project, ProjectStage

    engine, (boss_id, _, _) = mysql_db
    migration = import_module('db_migrations.versions.20261224_0001_stage_deliverables')
    def column_type():
        return next(c['type'] for c in inspect(engine).get_columns('project_stage') if c['name'] == 'deliverables')

    assert isinstance(column_type(), LONGTEXT)
    with engine.begin() as conn:
        conn.execute(text('ALTER TABLE project_stage MODIFY deliverables VARCHAR(255) NULL'))
    with Session(engine) as session:
        project = Project(project_no='contract', name='测试', project_type='b2b',
                          owner_user_id=boss_id, pm_user_id=boss_id, current_stage_code='contract')
        session.add(project); session.flush()
        stage = ProjectStage(project_id=project.id, stage_code='contract', stage_name='合同',
                             sequence_no=1, deliverables='旧' * 255)
        session.add(stage); session.commit()
        key = stage.id
        stage.deliverables = '长' * 256
        with pytest.raises(DataError):
            session.commit()
        session.rollback()
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()
        migration.upgrade()
    assert isinstance(column_type(), LONGTEXT)
    with Session(engine) as session:
        stage = session.get(ProjectStage, key)
        assert stage.deliverables == '旧' * 255
        for size in (256, 699, 30000):
            draft = ('正文\n' * size)[:size - 9] + 'END-C6-84'
            stage.deliverables = draft
            session.commit()
            session.refresh(stage)
            assert stage.deliverables == draft


@pytest.mark.parametrize('include_manager', [False, True])
def test_concurrent_leave_review_while_notification_waits(mysql_db, monkeypatch, include_manager):
    import asyncio
    from fastapi import BackgroundTasks
    from app.api import todo
    from app.core.exceptions import AtlasException
    from app.models.shared import WeChatNotifyBinding, WeChatPendingNotification
    from app.models.todo import LeaveRequest, LeaveStatus, NotificationLog

    engine, (boss_id, employee_id, _) = mysql_db
    with Session(engine) as session:
        second = User(display_name='Other L0')
        manager = User(display_name='Manager', manager_user_id=boss_id)
        session.add_all([second, manager, BeliPolicy(starts_on=date(2020, 1, 1))])
        session.flush()
        employee = session.get(User, employee_id)
        employee.manager_user_id = manager.id
        employee.leave_annual_remaining = 5
        leave = LeaveRequest(applicant_user_id=employee_id, leave_type='annual',
                             start_at=datetime(2026, 10, 16, 10), end_at=datetime(2026, 10, 16, 12))
        session.add_all([leave, WeChatNotifyBinding(user_id=employee_id, msg_service_key='synthetic')])
        session.commit()
        key = leave.id
        reviewers = [boss_id, second.id]
        if include_manager:
            reviewers.append(manager.id)

    started, release = Event(), Event()
    def delayed_send(*args):
        started.set()
        release.wait(timeout=10)
        return todo.SendOutcome.CHANNEL_INACTIVE, 'offline'
    monkeypatch.setattr(todo, 'send_wechat_text', delayed_send)
    ready = Barrier(len(reviewers))

    def review(index):
        tasks = BackgroundTasks()
        with Session(engine) as session:
            actor = session.get(User, reviewers[index])
            stale = session.get(LeaveRequest, key)
            assert stale.status == LeaveStatus.PENDING
            ready.wait(timeout=5)
            try:
                if index == 2:
                    todo.reject_leave_request(tasks, key, todo.TodoReviewAction(comment='reject'), session, actor)
                else:
                    todo.approve_leave_request(tasks, key, session, actor)
            except AtlasException as exc:
                assert exc.code == 409 and not tasks.tasks
                return exc.message
        asyncio.run(tasks())
        return 'winner'

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = [pool.submit(review, i) for i in range(len(reviewers))]
        try:
            assert started.wait(timeout=5)
            def check_pending():
                with Session(engine) as session:
                    return todo.list_team_pending_leave_requests(session, session.get(User, boss_id))['data']
            assert pool.submit(check_pending).result(timeout=3) == []
            # Every stale window must finish while the winning request's notification waits.
            completed = as_completed(results, timeout=3)
            for _ in reviewers[1:]:
                assert '无需重复审批' in next(completed).result()
        finally:
            release.set()
        outcomes = [future.result() for future in results]

    with Session(engine) as session:
        leave = session.get(LeaveRequest, key)
        approved = leave.status == LeaveStatus.APPROVED
        assert leave.status in (LeaveStatus.APPROVED, LeaveStatus.REJECTED)
        assert outcomes.count('winner') == 1
        assert reviewers[outcomes.index('winner')] == leave.approved_by_user_id
        label = '已批准' if approved else '已驳回'
        assert sum(label in result for result in outcomes) == len(reviewers) - 1
        assert approved or include_manager
        retry = session.exec(select(WeChatPendingNotification)).one()
        assert retry.recipient_user_id == employee_id and str(key) in retry.payload
        assert session.get(User, employee_id).leave_annual_remaining == (4.5 if approved else 5)
        assert len(session.exec(select(BeliLedger).where(BeliLedger.kind == 'leave')).all()) == int(approved)
        assert len(session.exec(select(NotificationLog).where(NotificationLog.leave_id == key)).all()) == 1
