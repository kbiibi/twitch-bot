"""Recency describes edits, never ordinary command execution."""
import sqlite3
import pytest
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import InputError
from twitch_bot.service import CommandService


def rows(store):
    return {row['name']:row for row in store.list_commands()}


async def test_recency_tracks_add_edit_options_and_status_but_not_usage(tmp_path):
    path=tmp_path/'commands.sqlite'
    with CommandStore(path) as store:
        assert rows(store)['cs']['update_order']==0
        store.add('hello','hello','mod')
        store.add_category('category','Minecraft','mod')
        store.add_prediction('prediction','Who?', ['one','two'],'mod')
        initial=rows(store)
        assert initial['hello']['update_order']<initial['category']['update_order']<initial['prediction']['update_order']
        assert initial['hello']['updated_at'].endswith('Z')
        await CommandService(store=store).execute('!hello',actor_id='mod',can_manage=True)
        assert rows(store)['hello']['update_order']==initial['hello']['update_order']
        store.edit_command('hello','hello')
        store.set_options('hello',store.options('hello'))
        store.set_command_enabled('hello',True)
        assert rows(store)['hello']['update_order']==initial['hello']['update_order']
        store.edit_command('hello','updated')
        edited=rows(store)['hello']['update_order']
        assert edited>initial['prediction']['update_order']
        store.set_options('hello',{'user_level':'everyone'})
        assert rows(store)['hello']['update_order']>edited
        store.set_command_enabled('hello',False)
        store.edit_command('cs','new response')
        assert rows(store)['cs']['update_order']>rows(store)['hello']['update_order']
        state=rows(store)
    with CommandStore(path) as store:
        assert rows(store)['cs']['update_order']==state['cs']['update_order']
        store.delete_command('hello')
        assert not store.connection.execute("SELECT 1 FROM command_activity WHERE name='hello'").fetchone()


def test_migration_uses_real_text_creation_dates_without_touching_builtins(tmp_path):
    path=tmp_path/'old.sqlite'
    with CommandStore(path) as store:
        store.add('old','first','mod')
        store.connection.execute("UPDATE custom_commands SET created_at='2020-01-02 03:04:05'")
        store.connection.execute('DROP TABLE command_activity')
        store.connection.commit()
    with CommandStore(path) as store:
        assert rows(store)['old']['updated_at']=='2020-01-02T03:04:05Z'
        assert rows(store)['cs']['updated_at']==''
        before=rows(store)['old']['update_order']
        with pytest.raises(InputError):store.edit_command('old','')
        assert rows(store)['old']['update_order']==before
