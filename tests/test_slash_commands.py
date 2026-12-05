from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from twitch_bot.slash_commands import execute
from twitch_bot.errors import UserError


def api():
    return SimpleNamespace(owner_access=AsyncMock(return_value=('42','owner-token')),
        channel=AsyncMock(return_value='42'),bot_scopes={'moderator:manage:banned_users'},
        bot_id='9',config=SimpleNamespace(bot_token='bot-token'),
        request=AsyncMock(return_value={'data':[{'id':'100'}]}))


@pytest.mark.parametrize('command,method,path,scope',[
    ('/mod viewer','POST','/moderation/moderators','channel:manage:moderators'),
    ('/unmod viewer','DELETE','/moderation/moderators','channel:manage:moderators'),
    ('/vip viewer','POST','/channels/vips','channel:manage:vips'),
    ('/unvip viewer','DELETE','/channels/vips','channel:manage:vips'),
    ('/ban viewer reason','POST','/moderation/bans','moderator:manage:banned_users'),
    ('/timeout viewer 60 reason','POST','/moderation/bans','moderator:manage:banned_users'),
    ('/unban viewer','DELETE','/moderation/bans','moderator:manage:banned_users'),
    ('/untimeout viewer','DELETE','/moderation/bans','moderator:manage:banned_users'),
    ('/warn viewer reason','POST','/moderation/warnings','moderator:manage:warnings'),
    ('/clear','DELETE','/moderation/chat','moderator:manage:chat_messages'),
    ('/delete message-id','DELETE','/moderation/chat','moderator:manage:chat_messages'),
    ('/slow 10','PATCH','/chat/settings','moderator:manage:chat_settings'),
    ('/slowoff','PATCH','/chat/settings','moderator:manage:chat_settings'),
    ('/followers 20','PATCH','/chat/settings','moderator:manage:chat_settings'),
    ('/followersoff','PATCH','/chat/settings','moderator:manage:chat_settings'),
    ('/subscribers','PATCH','/chat/settings','moderator:manage:chat_settings'),
    ('/emoteonlyoff','PATCH','/chat/settings','moderator:manage:chat_settings'),
    ('/uniquechat','PATCH','/chat/settings','moderator:manage:chat_settings'),
    ('/r9kbetaoff','PATCH','/chat/settings','moderator:manage:chat_settings'),
    ('/announce hello world','POST','/chat/announcements','moderator:manage:announcements'),
    ('/announcepurple hello','POST','/chat/announcements','moderator:manage:announcements'),
    ('/raid viewer','POST','/raids','channel:manage:raids'),
    ('/unraid','DELETE','/raids','channel:manage:raids'),
    ('/shoutout viewer','POST','/chat/shoutouts','moderator:manage:shoutouts'),
    ('/commercial 60','POST','/channels/commercial','channel:edit:commercial'),
    ('/marker test','POST','/streams/markers','channel:manage:broadcast'),
    ('/shield','PUT','/moderation/shield_mode','moderator:manage:shield_mode'),
    ('/automod allow message-id','POST','/moderation/automod/message','moderator:manage:automod'),
])
async def test_dispatch_uses_selected_owner_scope(command,method,path,scope):
    client=api()
    assert (await execute(client,command,'owner')).endswith('выполнено')
    client.owner_access.assert_awaited_once_with(scope)
    call=client.request.call_args
    assert call.args==(method,path)
    assert call.kwargs['token']=='owner-token'


async def test_timeout_uses_bot_identity_and_exact_body():
    client=api()
    await execute(client,'/timeout @Viewer 60 repeated spam','bot')
    client.owner_access.assert_not_awaited()
    client.request.assert_awaited_with('POST','/moderation/bans',
        params={'broadcaster_id':'42','moderator_id':'9'},
        body={'data':{'user_id':'100','duration':60,'reason':'repeated spam'}},token='bot-token')


async def test_mod_cannot_borrow_owner_and_missing_bot_scope_cannot_fallback():
    for text in ['/mod viewer','/clear']:
        client=api()
        with pytest.raises(UserError):
            await execute(client,text,'bot')
        client.owner_access.assert_not_awaited()
        client.request.assert_not_awaited()


@pytest.mark.parametrize('text',['/pin test','/host viewer','/mod','/mod x y','/timeout x 0','/timeout x 1209601','/slow 121','/followers -1','/clear x','/delete','/warn x','/commercial 31','/automod allow','/shield x','/subscribers yes','/unraid x'])
async def test_invalid_commands_never_mutate(text):
    client=api()
    with pytest.raises(UserError):
        await execute(client,text,'owner')
    client.request.assert_not_awaited()


async def test_owner_access_denial_prevents_action():
    client=api()
    client.owner_access.side_effect=UserError('Wrong owner')
    with pytest.raises(UserError,match='channel:manage:moderators'):
        await execute(client,'/mod viewer','owner')
    client.request.assert_not_awaited()


async def test_api_rejection_not_reported_as_success():
    client=api()
    client.request.side_effect=UserError('Twitch denied')
    with pytest.raises(UserError,match='Twitch denied'):
        await execute(client,'/clear','owner')


@pytest.mark.parametrize('command,params,body',[
    ('/mod viewer',{'broadcaster_id':'42','user_id':'100'},None),
    ('/followers 60',{'broadcaster_id':'42','moderator_id':'42'}, {'follower_mode':True,'follower_mode_duration':60}),
    ('/slowoff',{'broadcaster_id':'42','moderator_id':'42'},{'slow_mode':False}),
    ('/raid viewer',{'from_broadcaster_id':'42','to_broadcaster_id':'100'},None),
    ('/shoutout viewer',{'from_broadcaster_id':'42','to_broadcaster_id':'100','moderator_id':'42'},None),
    ('/automod deny message-id',None,{'user_id':'42','msg_id':'message-id','action':'DENY'}),
    ('/commercial 30',None,{'broadcaster_id':'42','length':30}),
    ('/marker hello',None,{'user_id':'42','description':'hello'}),
])
async def test_exact_payloads(command,params,body):
    client=api()
    await execute(client,command,'owner')
    assert client.request.call_args.kwargs['params']==params
    assert client.request.call_args.kwargs['body']==body
