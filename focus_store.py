# -*- coding: utf-8 -*-
"""Persistent last-played state for script.arcticfuse.focus.

CoreELEC's forced reboot (``sync; reboot -f``) skips Kodi's graceful shutdown,
so ``lastplayed`` in the video database may not be up to date when Kodi comes
back.  This module keeps one small JSON file in the add-on's profile data
directory so that the poster wall and the episode list can still restore focus
to the last played movie/episode after a hard reboot.

All operations are best-effort and never raise to the caller.
"""
import json
import os
import time

import xbmc

try:
    import xbmcvfs
    translate_path = xbmcvfs.translatePath
except (ImportError, AttributeError):  # Kodi 18 compatibility
    translate_path = xbmc.translatePath

ADDON_ID = 'script.arcticfuse.focus'
VIDEO_PLAYER = 1
STATE_FILENAME = 'last_played.json'

# Full property set for library items; Kodi ignores properties that do not
# apply to the current player.  The fallback set is used if an older Kodi
# build rejects one of the extended properties.
PLAYER_PROPERTIES = [
    'title', 'showtitle', 'season', 'episode', 'tvshowid',
    'file', 'year', 'lastplayed', 'playcount',
]
PLAYER_PROPERTIES_FALLBACK = ['title', 'season', 'episode', 'showtitle']


def log(message, level=xbmc.LOGINFO):
    xbmc.log('[%s] %s' % (ADDON_ID, message), level)


def as_int(value, default=-1):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def jsonrpc(method, params):
    """Return the full JSON-RPC response (including any error), or {}."""
    payload = {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps(payload)))
    except (TypeError, ValueError, RuntimeError) as error:
        log('jsonrpc %s failed: %s' % (method, error), xbmc.LOGWARNING)
        return {}


def rpc_result(method, params):
    return jsonrpc(method, params).get('result') or {}


def state_path():
    """Absolute path of the persisted state file, or None if unusable."""
    try:
        directory = translate_path('special://profile/addon_data/%s/' % ADDON_ID)
        if not directory:
            return None
        if not os.path.isdir(directory):
            os.makedirs(directory)
        return os.path.join(directory, STATE_FILENAME)
    except (OSError, TypeError, ValueError) as error:
        log('cannot access addon data dir: %s' % error, xbmc.LOGWARNING)
        return None


def current_playback_item():
    """Normalised record for the currently playing library movie/episode."""
    for properties in (PLAYER_PROPERTIES, PLAYER_PROPERTIES_FALLBACK):
        response = jsonrpc('Player.GetItem', {
            'playerid': VIDEO_PLAYER,
            'properties': properties,
        })
        if response.get('error'):
            continue
        item = (response.get('result') or {}).get('item') or {}
        if not isinstance(item, dict):
            return None
        kind = item.get('type')
        dbid = as_int(item.get('id'), -1)
        if kind not in ('movie', 'episode') or dbid <= 0:
            return None
        return {
            'type': kind,
            'id': dbid,
            'title': item.get('title') or '',
            'showtitle': item.get('showtitle') or '',
            'season': as_int(item.get('season'), -1),
            'episode': as_int(item.get('episode'), -1),
            'tvshowid': as_int(item.get('tvshowid'), -1),
            'file': item.get('file') or '',
            'year': as_int(item.get('year'), -1),
            'lastplayed': item.get('lastplayed') or '',
            'saved_at': int(time.time()),
        }
    return None


def sync_disk():
    """Flush filesystem buffers before a forced reboot."""
    try:
        os.sync()
    except (AttributeError, OSError):
        pass


def save_record(record, sync_disk_now=False):
    """Atomically write ``record`` so an abrupt reboot cannot truncate it."""
    path = state_path()
    if not path or not isinstance(record, dict):
        return None
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(record, handle, ensure_ascii=False, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        directory_fd = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        if sync_disk_now:
            sync_disk()
        log('saved last played %s id=%s title=%s'
            % (record.get('type'), record.get('id'), record.get('title')))
        return record
    except (OSError, TypeError, ValueError) as error:
        log('failed to save last played: %s' % error, xbmc.LOGWARNING)
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return None


def remember_current(sync_disk_now=False):
    """Persist the currently playing library item; keep the old record otherwise."""
    record = current_playback_item()
    if not record:
        return None
    return save_record(record, sync_disk_now=sync_disk_now)


def load_last_played():
    """Return the persisted last-played record, or None."""
    path = state_path()
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            record = json.load(handle)
        if (isinstance(record, dict)
                and record.get('type') in ('movie', 'episode')
                and as_int(record.get('id'), -1) > 0):
            return record
    except (OSError, TypeError, ValueError) as error:
        log('failed to read last played: %s' % error, xbmc.LOGWARNING)
    return None
