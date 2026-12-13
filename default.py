# -*- coding: utf-8 -*-
"""Arctic Fuse 3 focus helper (optionally used by other skins).

Called from a skin:
    RunScript(script.arcticfuse.focus, open, <window id>, <container id>)
    RunScript(script.arcticfuse.focus, playlist, <container id>)
    RunScript(script.arcticfuse.focus, wall, <container id>)
    RunScript(script.arcticfuse.focus, stream, audio|subtitle[, window[, list[, threshold]]])
    RunScript(script.arcticfuse.focus, stream_prepare, audio|subtitle[, window[, list[, threshold]]])
    RunScript(script.arcticfuse.focus, reboot[, reboot|android])
"""
import json
import subprocess
import sys

import xbmc

ADDON_ID = 'script.arcticfuse.focus'

# Defaults for Arctic Fuse 3; other skins can pass their own window/list ids.
STREAM_DEFAULTS = {
    'audio': (1146, 6206),
    'subtitle': (1147, 6207),
}
STREAM_KEYS = {
    'audio': ('audiostreams', 'currentaudiostream'),
    'subtitle': ('subtitles', 'currentsubtitle'),
}
STREAM_TARGET_PROPERTY = 'ArcticFuse.Focus.StreamTarget'


def log(message, level=xbmc.LOGINFO):
    xbmc.log('[%s] %s' % (ADDON_ID, message), level)


def info(label):
    try:
        return xbmc.getInfoLabel(label)
    except Exception:  # noqa: BLE001 - never break the UI for a focus helper
        return ''


def as_int(value, default=-1):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def jsonrpc(method, params):
    payload = {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps(payload))).get('result', {})
    except Exception as error:  # noqa: BLE001
        log('jsonrpc %s failed: %s' % (method, error), xbmc.LOGWARNING)
        return {}


def set_focus(control_id, index):
    if control_id <= 0 or index < 0:
        return
    xbmc.executebuiltin('SetFocus(%d,%d,absolute)' % (control_id, index))
    log('focused control %d at index %d' % (control_id, index))


def item_count(control_id):
    return as_int(info('Container(%d).NumItems' % control_id), 0)


def wait_for_items(control_id, monitor, timeout=3.0):
    elapsed = 0.0
    while elapsed < timeout:
        if item_count(control_id) > 0:
            return True
        if monitor.waitForAbort(0.1):
            return False
        elapsed += 0.1
    return item_count(control_id) > 0


def focus_playlist(control_id):
    """Focus the entry that is currently playing (PlaylistPosition is 1-based)."""
    monitor = xbmc.Monitor()
    if not wait_for_items(control_id, monitor):
        return
    if as_int(info('VideoPlayer.PlaylistLength'), 0) <= 1:
        return
    position = as_int(info('VideoPlayer.PlaylistPosition'), 0)
    if position <= 0:
        return
    if as_int(info('Container(%d).CurrentItem' % control_id), 0) == position:
        return
    set_focus(control_id, position - 1)


def playing_episode_id():
    item = jsonrpc('Player.GetItem', {
        'playerid': 1,
        'properties': ['title', 'season', 'episode', 'showtitle'],
    }).get('item', {})
    if item.get('type') == 'episode':
        return item.get('id')
    return None


def season_context(control_id):
    """Identify the show and season shown by the wall from one of its episodes."""
    dbid = as_int(info('Container(%d).ListItem.DBID' % control_id), -1)
    if dbid <= 0:
        return None, None
    details = jsonrpc('VideoLibrary.GetEpisodeDetails', {
        'episodeid': dbid,
        'properties': ['season', 'tvshowid'],
    }).get('episodedetails', {})
    return details.get('tvshowid'), details.get('season')


def pick_index(episodes, playing_id, last_played_id):
    ids = [episode.get('episodeid') for episode in episodes]
    if playing_id in ids:
        return ids.index(playing_id)
    if last_played_id in ids:
        return ids.index(last_played_id)
    return -1


def focus_wall(control_id):
    """Focus the playing (or last played) episode in a season wall."""
    monitor = xbmc.Monitor()
    if not wait_for_items(control_id, monitor):
        return
    # Only position the wall when it opens on its first item; if the user already
    # navigated (Kodi remembers the container cursor), never yank the focus away.
    if as_int(info('Container(%d).CurrentItem' % control_id), 0) > 1:
        return
    tvshow_id, season = season_context(control_id)
    if tvshow_id is None or season is None:
        return

    episodes = jsonrpc('VideoLibrary.GetEpisodes', {
        'tvshowid': tvshow_id,
        'season': season,
        'properties': ['episode', 'lastplayed'],
        'sort': {'method': 'episode', 'order': 'ascending'},
    }).get('episodes', [])
    if not episodes:
        return

    latest = None
    for episode in episodes:
        played = episode.get('lastplayed') or ''
        if played and (latest is None or played > latest[1]):
            latest = (episode.get('episodeid'), played)
    last_played_id = latest[0] if latest else None

    index = pick_index(episodes, playing_episode_id(), last_played_id)
    if index < 0:
        return
    if as_int(info('Container(%d).CurrentItem' % control_id), 0) == index + 1:
        return
    set_focus(control_id, index)


def open_playlist(window_id, control_id):
    """Open the OSD playlist with focus already on the playing entry (no visible jump)."""
    position = as_int(info('VideoPlayer.PlaylistPosition'), 1)
    index = max(position - 1, 0)
    xbmc.executebuiltin('ActivateWindowAndFocus(%d,%d,%d)' % (window_id, control_id, index))
    log('opened window %d with focus at index %d' % (window_id, index))


def stream_target(stream_type, threshold=5):
    """Current stream index when the panel has more options than fit (else 0)."""
    streams_key, current_key = STREAM_KEYS[stream_type]
    result = jsonrpc('Player.GetProperties', {
        'playerid': 1,
        'properties': [streams_key, current_key],
    })
    streams = result.get(streams_key) or []
    count = len(streams)
    current = (result.get(current_key) or {}).get('index')
    if count > threshold and current is not None and current < count:
        return count, current
    return count, 0


def open_stream_panel(stream_type, window_id=None, control_id=None, threshold=5, open_window=True):
    """Position the audio/subtitle stream panel on the checked entry without scrolling.

    The target index is stored in a window property for skins that open the panel
    themselves, then SetFocus() is scheduled from the main thread two seconds later
    (the plugin list is bound asynchronously, so an immediate focus would be lost).
    """
    if stream_type not in STREAM_KEYS:
        log('unknown stream type: %s' % stream_type, xbmc.LOGWARNING)
        return
    default_window, default_control = STREAM_DEFAULTS[stream_type]
    window_id = window_id if window_id and window_id > 0 else default_window
    control_id = control_id if control_id and control_id > 0 else default_control
    threshold = threshold if threshold >= 0 else 5

    count, target = stream_target(stream_type, threshold)
    log('%s streams: count=%d target=%d window=%d control=%d'
        % (stream_type, count, target, window_id, control_id))
    xbmc.executebuiltin('SetProperty(%s,%d,Home)' % (STREAM_TARGET_PROPERTY, target))
    if open_window:
        xbmc.executebuiltin('ActivateWindow(%d)' % window_id)
    xbmc.executebuiltin(
        'AlarmClock(arcticfuse_focus_stream,SetFocus(%d,%d,absolute),00:02,silent)'
        % (control_id, target)
    )


def reboot(mode='reboot'):
    """Forced reboot helper for CoreELEC (no graceful Kodi shutdown)."""
    mode = (mode or 'reboot').lower()
    log('reboot mode=%s' % mode)
    try:
        xbmc.executebuiltin('Dialog.Close(all,true)')
    except Exception:  # noqa: BLE001
        pass
    try:
        if mode == 'android':
            subprocess.Popen(['/usr/sbin/rebootfromnand'])
            subprocess.Popen(['/bin/sh', '-c', 'sleep 2; sync; /sbin/reboot -f'])
        else:
            subprocess.Popen(['/bin/sh', '-c', 'sync; /sbin/reboot -f'])
    except Exception as error:  # noqa: BLE001
        log('reboot failed: %s' % error, xbmc.LOGERROR)


def main():
    arguments = [argument.lower() for argument in sys.argv[1:]]
    if not arguments:
        return
    mode = arguments[0]

    def arg_int(index, default=-1):
        return as_int(arguments[index], default) if len(arguments) > index else default

    def arg_str(index, default=''):
        return arguments[index] if len(arguments) > index else default

    if mode == 'open':
        open_playlist(arg_int(1), arg_int(2))
    elif mode == 'playlist':
        focus_playlist(arg_int(1))
    elif mode == 'wall':
        focus_wall(arg_int(1))
    elif mode in ('stream', 'stream_prepare'):
        open_stream_panel(
            arg_str(1),
            window_id=arg_int(2, -1),
            control_id=arg_int(3, -1),
            threshold=arg_int(4, 5),
            open_window=(mode == 'stream'),
        )
    elif mode == 'reboot':
        reboot(arg_str(1, 'reboot'))
    else:
        log('unknown mode: %s' % mode, xbmc.LOGWARNING)


if __name__ == '__main__':
    main()
