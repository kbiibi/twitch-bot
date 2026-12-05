import sqlite3
import pytest
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import InputError


def test_audit_history_and_notes_follow_channel_after_restart(tmp_path):
    path=tmp_path/'db'
    with CommandStore(path) as store:
        store.bind_audit_channel('Alpha')
        store.record_audit(actor_id='1',actor_name='mod',source='chat',action='Alpha action')
        first=store.audit_entries()['entries'][0]['id']
        store.set_audit_note(first,'Исправил ошибку')
        store.bind_audit_channel('beta')
        assert store.audit_entries()['total']==0
        store.record_audit(actor_id='1',actor_name='mod',source='panel',action='Beta action')
        assert store.audit_entries(search='Alpha')['total']==0
        with pytest.raises(InputError):store.set_audit_note(first,'Не тот канал')
        with pytest.raises(InputError):store.set_audit_actor_label(first,'someone')
        store.bind_audit_channel('alpha')
        entry=store.audit_entries()['entries'][0]
        assert entry['id']==first and entry['note']=='Исправил ошибку'
        assert store.audit_entries()['total']==1
    with CommandStore(path) as store:
        store.bind_audit_channel('beta')
        assert [r['action'] for r in store.audit_entries()['entries']]==['Beta action']


def test_legacy_records_use_recorded_channel_and_claim_unknown_only_once(tmp_path):
    path=tmp_path/'legacy'
    with CommandStore(path) as store:
        store.record_audit(actor_id='',actor_name='mod',source='twitch',action='Old alpha',details={'Канал':'#alpha'})
        store.record_audit(actor_id='',actor_name='mod',source='twitch',action='Old beta',details={'Канал':'beta'})
        store.record_audit(actor_id='web',actor_name='panel',source='panel',action='Old unknown')
    with sqlite3.connect(path) as db:
        db.execute('DROP INDEX moderation_log_channel')
        db.execute('ALTER TABLE moderation_log DROP COLUMN channel')
    with CommandStore(path) as store:
        store.bind_audit_channel('alpha')
        assert {r['action'] for r in store.audit_entries()['entries']}=={'Old alpha','Old unknown'}
        store.bind_audit_channel('beta')
        assert [r['action'] for r in store.audit_entries()['entries']]==['Old beta']
