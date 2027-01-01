# -*- coding: utf-8 -*-
"""Arctic Fuse 3 focus helper (optionally used by other skins).

Called from a skin:
    RunScript(script.arcticfuse.focus, open, <window id>, <container id>)
    RunScript(script.arcticfuse.focus, playlist, <container id>)
    RunScript(script.arcticfuse.focus, wall, <container id>)
    RunScript(script.arcticfuse.focus, list, <container id>[, progress|lastplayed])
    RunScript(script.arcticfuse.focus, remember)
    RunScript(script.arcticfuse.focus, stream, audio|subtitle[, window[, list[, threshold]]])
    RunScript(script.arcticfuse.focus, stream_prepare, audio|subtitle[, window[, list[, threshold]]])
    RunScript(script.arcticfuse.focus, reboot[, reboot|android])
"""
import re
import subprocess
import sys
import time

import xbmc

from focus_store import (
    current_playback_item,
    load_last_played,
    remember_current,
    rpc_result,
)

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
FOCUS_GUARD_PROPERTY = 'ArcticFuse.Focus.LastSet'
MAX_SCAN = 400  # upper bound for scanning a wall/list container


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
    return rpc_result(method, params)


def set_focus(control_id, index):
    if control_id <= 0 or index < 0:
        return
    key = '%d:%d' % (control_id, index)
    now = time.time()
    last = info('Window(home).Property(%s)' % FOCUS_GUARD_PROPERTY)
    if last:
        parts = last.split(':')
        if (len(parts) == 3 and '%s:%s' % (parts[0], parts[1]) == key
                and now - (as_int(parts[2], 0) / 1000.0) < 1.0):
            # Guard against re-entrant onfocus triggers focusing the same item.
            return
    xbmc.executebuiltin('SetProperty(%s,%s,%d,home)'
                        % (FOCUS_GUARD_PROPERTY, key, int(now * 1000)))
    xbmc.executebuiltin('SetFocus(%d,%d,absolute)' % (control_id, index))
    log('focused control %d at index %d' % (control_id, index))


def item_count(control_id):
    return as_int(info('Container(%d).NumItems' % control_id), 0)


def container_signature(control_id):
    """Cheap fingerprint of a container (item count + edge DBIDs)."""
    count = item_count(control_id)
    if count <= 0:
        return (0, '', '')
    # NumItems excludes a leading '..' row while ListItemAbsolute counts it,
    # so the last real item can sit at index count.
    last = min(count, MAX_SCAN)
    return (count,
            info('Container(%d).ListItemAbsolute(0).DBID' % control_id),
            info('Container(%d).ListItemAbsolute(%d).DBID' % (control_id, last)))


def expected_item_count(control_id):
    """Full item count for a plain library container, or -1 when unknown."""
    folder = info('Container(%d).FolderPath' % control_id) or ''
    if '?' in folder:
        return -1  # filtered or custom-sorted views may not match the library total
    if folder.startswith('videodb://movies/titles'):
        result = jsonrpc('VideoLibrary.GetMovies', {'limits': {'start': 0, 'end': 1}})
        return as_int((result.get('limits') or {}).get('total'), -1)
    tvshow_id, season = season_from_folder(control_id)
    if tvshow_id is not None and season is not None and season >= 0:
        episodes = episodes_for(tvshow_id, season)
        if episodes:
            return len(episodes)
    return -1


def wait_for_items(control_id, monitor, timeout=4.0, stable=0.2, poll=0.05):
    """Wait until the container is complete and its shape has settled."""
    expected = expected_item_count(control_id)
    if expected <= 0:
        # Filtered / special views have no reliable total; give them a slightly
        # longer quiet period before trusting the list.
        stable = max(stable, 0.25)
    elapsed = 0.0
    previous = None
    stable_since = None
    while elapsed < timeout:
        count = item_count(control_id)
        if count > 0 and (expected <= 0 or count >= expected):
            signature = container_signature(control_id)
            if signature == previous:
                if stable_since is None:
                    stable_since = elapsed
                elif elapsed - stable_since >= stable:
                    return True
            else:
                stable_since = None
                previous = signature
        if monitor.waitForAbort(poll):
            return False
        elapsed += poll
    return item_count(control_id) > 0


def stable_index(monitor, compute, timeout=0.5, interval=0.05):
    """Recompute a target index until two consecutive reads agree."""
    elapsed = 0.0
    previous = None
    while elapsed < timeout:
        current = compute()
        if current >= 0 and current == previous:
            return current
        previous = current
        if monitor.waitForAbort(interval):
            return -1
        elapsed += interval
    return previous if previous is not None and previous >= 0 else -1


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
    if as_int(info('Container(%d).CurrentItem' % control_id), -1) == position - 1:
        return
    set_focus(control_id, position - 1)


def season_from_folder(control_id):
    """Parse tvshowid/season from a videodb:// tvshow folder path.

    Returns (tvshow_id, season); season may be negative for special views
    (e.g. -2 for the "all episodes" list) or None when the path has no season
    segment (the season list of a show).
    """
    folder = info('Container(%d).FolderPath' % control_id) or ''
    match = re.search(
        r'videodb://tvshows/titles/(\d+)(?:/(-?\d+))?', folder, re.IGNORECASE)
    if match:
        season = int(match.group(2)) if match.group(2) is not None else None
        return int(match.group(1)), season
    match = re.search(r'[?&]tvshowid=(\d+)', folder)
    if match:
        return int(match.group(1)), None
    return None, None


def season_scope(control_id):
    """Library episodes covered by an episode-list folder (season or whole show)."""
    tvshow_id, season = season_from_folder(control_id)
    if tvshow_id is None:
        return []
    episodes = []
    if season is not None and season >= 0:
        episodes = episodes_for(tvshow_id, season)
    if not episodes:
        episodes = episodes_for(tvshow_id)
    return episodes


def entry_identity(entry):
    return (as_int(entry.get('dbid'), -1) > 0
            or bool((entry.get('title') or '').strip())
            or bool((entry.get('file') or '').strip()))


def container_entries(control_id):
    """Every real entry of a container, including a leading '..' row.

    Kodi's Container.NumItems leaves out the '..' navigation row while
    ListItemAbsolute() indexes include it: a folder with N items exposes
    indices 0 (parent) .. N (last real item), and the extra read past the end
    returns empty fields.  Read one past NumItems and drop trailing
    placeholders so the last real item is never missed.
    """
    count = min(item_count(control_id), MAX_SCAN)
    if count <= 0:
        return []
    entries = [read_entry(control_id, index) for index in range(count + 1)]
    while entries and not entry_identity(entries[-1]):
        entries.pop()
    return entries


def first_dbid(control_id):
    """First valid library DBID in a container (item 0 may be the '..' folder)."""
    for entry in container_entries(control_id):
        dbid = as_int(entry.get('dbid'), -1)
        if dbid > 0:
            return dbid
    return -1


def season_context(control_id):
    """Identify the show and season shown by the wall/list from its folder path.

    Only trust the folder path: looking up an arbitrary container DBID with
    GetEpisodeDetails can collide with movie ids (episode ids and movie ids use
    separate id spaces) and turn a movie wall into a bogus season context.
    """
    return season_from_folder(control_id)


def db_recent_candidate(control_id):
    """Fallback: most recently played item in the video database."""
    episodes = season_scope(control_id)
    if episodes:
        latest = None
        for episode in episodes:
            played = episode.get('lastplayed') or ''
            if played and (latest is None or played > latest[1]):
                latest = (episode, played)
        if latest:
            episode = latest[0]
            return {
                'type': 'episode',
                'id': as_int(episode.get('episodeid'), -1),
                'title': episode.get('title') or '',
                'showtitle': episode.get('showtitle') or '',
                'season': as_int(episode.get('season'), -1),
                'episode': as_int(episode.get('episode'), -1),
                'tvshowid': as_int(episode.get('tvshowid'), -1),
                'file': episode.get('file') or '',
            }
    elif season_from_folder(control_id)[0] is None:
        movies = jsonrpc('VideoLibrary.GetMovies', {
            'properties': ['title', 'file', 'year', 'lastplayed'],
            'sort': {'method': 'lastplayed', 'order': 'descending'},
            'limits': {'start': 0, 'end': 1},
        }).get('movies') or []
        if movies:
            movie = movies[0]
            return {
                'type': 'movie',
                'id': as_int(movie.get('movieid'), -1),
                'title': movie.get('title') or '',
                'file': movie.get('file') or '',
                'year': as_int(movie.get('year'), -1),
            }
    return None


def focus_candidates(control_id):
    """Ordered targets: playing item, persisted last played, database last played."""
    candidates = []
    playing = current_playback_item()
    if playing:
        candidates.append(playing)
    saved = load_last_played()
    if saved and all(
            (saved.get('type'), saved.get('id')) != (item.get('type'), item.get('id'))
            for item in candidates):
        candidates.append(saved)
    recent = db_recent_candidate(control_id)
    if recent and as_int(recent.get('id'), -1) > 0 and all(
            (recent.get('type'), recent.get('id')) != (item.get('type'), item.get('id'))
            for item in candidates):
        candidates.append(recent)
    return candidates


def read_entry(control_id, index):
    """Read identity fields of one container item without moving the cursor."""
    prefix = 'Container(%d).ListItemAbsolute(%d).' % (control_id, index)
    return {
        'dbid': as_int(info(prefix + 'DBID'), -1),
        'title': info(prefix + 'Title'),
        'showtitle': info(prefix + 'TVShowTitle') or info(prefix + 'ShowTitle'),
        'season': as_int(info(prefix + 'Season'), -1),
        'episode': as_int(info(prefix + 'Episode'), -1),
        'file': info(prefix + 'FileNameAndPath'),
    }


def type_conflict(entry, candidate):
    """Guard against a movie DBID colliding with an episode DBID."""
    kind = candidate.get('type')
    entry_is_episode = (as_int(entry.get('season'), -1) > 0
                        or as_int(entry.get('episode'), -1) > 0
                        or bool((entry.get('showtitle') or '').strip()))
    if kind == 'episode':
        candidate_has_episode_hints = (
            as_int(candidate.get('season'), -1) > 0
            or as_int(candidate.get('episode'), -1) > 0
            or bool((candidate.get('showtitle') or '').strip()))
        return candidate_has_episode_hints and not entry_is_episode
    if kind == 'movie':
        return entry_is_episode
    return False


def same_text(left, right):
    left = (left or '').strip().lower()
    right = (right or '').strip().lower()
    return bool(left and right) and left == right


def same_path(left, right):
    left = (left or '').strip().lower().replace('\\', '/')
    right = (right or '').strip().lower().replace('\\', '/')
    return bool(left and right) and (
        left == right or left.endswith('/' + right) or right.endswith('/' + left))


def match_candidate(entry, candidate):
    """Match one container entry against a playback/last-played candidate."""
    entry_id = as_int(entry.get('dbid'), -1)
    candidate_id = as_int(candidate.get('id'), -1)
    if (entry_id > 0 and candidate_id > 0 and entry_id == candidate_id
            and not type_conflict(entry, candidate)):
        return True
    if same_path(entry.get('file'), candidate.get('file')):
        return True
    if not same_text(entry.get('title'), candidate.get('title')):
        return False
    if candidate.get('type') == 'episode':
        season = as_int(candidate.get('season'), -1)
        episode = as_int(candidate.get('episode'), -1)
        if season > 0 and as_int(entry.get('season'), -1) != season:
            return False
        if episode > 0 and as_int(entry.get('episode'), -1) != episode:
            return False
        if (same_text(entry.get('showtitle'), candidate.get('showtitle')) is False
                and (entry.get('showtitle') or '').strip()
                and (candidate.get('showtitle') or '').strip()):
            return False
    return True


def find_index(control_id, candidates):
    """Locate the first matching candidate inside the wall/list container."""
    entries = container_entries(control_id)
    if not entries:
        return -1
    dbids = [as_int(entry.get('dbid'), -1) for entry in entries]

    # Fast path for video-library containers: every item exposes a DBID.
    for candidate in candidates:
        target = as_int(candidate.get('id'), -1)
        if target <= 0:
            continue
        for index, dbid in enumerate(dbids):
            if dbid == target and not type_conflict(entries[index], candidate):
                return index

    # Fallback for plugin-built lists (TMDBHelper etc.) without library DBIDs.
    for candidate in candidates:
        for index, entry in enumerate(entries):
            if match_candidate(entry, candidate):
                return index
    return -1


def focus_view(control_id, mode='wall'):
    """Focus the playing / last played movie or episode in a wall or list."""
    start = time.time()
    monitor = xbmc.Monitor()
    if not wait_for_items(control_id, monitor):
        return
    candidates = focus_candidates(control_id)
    if not candidates:
        log('%s: no candidate in control %d' % (mode, control_id))
        return
    index = stable_index(monitor, lambda: find_index(control_id, candidates))
    if index < 0:
        log('%s: no matching last played item in control %d' % (mode, control_id))
        return
    if as_int(info('Container(%d).CurrentItem' % control_id), -1) == index:
        return
    log('%s: focus index %d in control %d (%.2fs)'
        % (mode, index, control_id, time.time() - start))
    set_focus(control_id, index)


SEASON_EPISODE_PROPERTIES = [
    'title', 'showtitle', 'season', 'episode', 'tvshowid', 'file',
    'lastplayed', 'playcount', 'resume',
]


def episodes_for(tvshow_id, season=None):
    params = {
        'tvshowid': tvshow_id,
        'properties': SEASON_EPISODE_PROPERTIES,
        'sort': {'method': 'episode', 'order': 'ascending'},
    }
    if season is not None:
        params['season'] = season
    return jsonrpc('VideoLibrary.GetEpisodes', params).get('episodes') or []


def season_episodes(control_id):
    """Map episodeid -> library details for the episodes shown by a container."""
    episodes = season_scope(control_id)
    if not episodes:
        # FolderPath may carry a seasonid instead of a season number, or the
        # view may be a filter across shows; fall back to the show/season of an
        # actual episode in the container.
        dbid = first_dbid(control_id)
        if dbid > 0:
            details = jsonrpc('VideoLibrary.GetEpisodeDetails', {
                'episodeid': dbid,
                'properties': ['season', 'tvshowid'],
            }).get('episodedetails', {})
            tvshow_id = as_int(details.get('tvshowid'), -1)
            real_season = as_int(details.get('season'), -1)
            if tvshow_id > 0 and real_season >= 0:
                episodes = episodes_for(tvshow_id, real_season)
    return {as_int(episode.get('episodeid'), -1): episode
            for episode in episodes if as_int(episode.get('episodeid'), -1) > 0}


def episode_for_entry(entry, episodes):
    """Associate a container entry with its library episode record."""
    dbid = as_int(entry.get('dbid'), -1)
    if dbid > 0 and dbid in episodes:
        return episodes[dbid]
    for episode in episodes.values():
        if same_path(entry.get('file'), episode.get('file')):
            return episode
        if not same_text(entry.get('title'), episode.get('title')):
            continue
        episode_number = as_int(episode.get('episode'), -1)
        season_number = as_int(episode.get('season'), -1)
        if episode_number > 0 and as_int(entry.get('episode'), -1) != episode_number:
            continue
        if season_number > 0 and as_int(entry.get('season'), -1) != season_number:
            continue
        return episode
    return None


def is_completed(episode):
    """A library episode is considered finished once playcount > 0."""
    return bool(episode) and as_int(episode.get('playcount'), 0) > 0


def episode_anchor(control_id, records):
    """Index of the episode the list should treat as its anchor.

    Prefer an explicit candidate (currently playing, persisted last played,
    most recent library item); when none of those is in this list (e.g. the
    persisted record belongs to a movie, or a filtered view excludes it) use
    the most recently played episode among the listed ones.
    """
    index = find_index(control_id, focus_candidates(control_id))
    if index >= 0:
        return index
    latest = None
    for position, record in enumerate(records):
        played = (record or {}).get('lastplayed') or ''
        if played and (latest is None or played > latest[1]):
            latest = (position, played)
    return latest[0] if latest else -1


def focus_unwatched(control_id, mode='list', strategy='progress', retry=False):
    """Focus an episode according to playback completion in an episode list.

    The last completed episode (playcount > 0, list order) is the lower bound:
    only episodes after it are eligible, and the earliest unfinished one wins
    (so several unfinished episodes resolve to the front-most one after the
    last watched episode, never back to an earlier skipped episode).  When no
    unfinished episode exists after that bound, fall back to the last played
    anchor.  Non-episode lists fall back to the plain last-played logic.
    """
    start = time.time()
    monitor = xbmc.Monitor()
    if not wait_for_items(control_id, monitor):
        return
    episodes = season_episodes(control_id)
    if not episodes:
        focus_view(control_id, mode)
        return
    entries = container_entries(control_id)
    records = [episode_for_entry(entry, episodes) for entry in entries]
    # List items can be bound asynchronously right after a window/focus change;
    # wait briefly, then schedule one delayed retry instead of guessing.
    elapsed = 0.0
    while not any(records) and elapsed < 0.3:
        if monitor.waitForAbort(0.05):
            return
        elapsed += 0.05
        entries = container_entries(control_id)
        records = [episode_for_entry(entry, episodes) for entry in entries]
    if not any(records):
        if not retry and season_from_folder(control_id)[0] is not None:
            xbmc.executebuiltin(
                'AlarmClock(arcticfuse_focus_retry,RunScript(%s,list,%d,%s,retry),00:01,silent)'
                % (ADDON_ID, control_id, strategy))
        return
    anchor = stable_index(
        monitor, lambda: episode_anchor(control_id, records))
    count = len(records)

    lower = -1
    for index in range(count):
        if records[index] is not None and is_completed(records[index]):
            lower = index

    target = -1
    for index in range(lower + 1, count):
        if records[index] is not None and not is_completed(records[index]):
            target = index
            reason = ('first unfinished after last watched'
                      if lower >= 0 else 'first unfinished')
            break
    if target < 0 and anchor >= 0:
        target = anchor
        reason = ('nothing unfinished after last watched, back to last played'
                  if lower >= 0 else 'all watched, back to last played')
    if target < 0:
        log('%s: no episode to focus in control %d' % (mode, control_id))
        return
    if as_int(info('Container(%d).CurrentItem' % control_id), -1) == target:
        return
    log('%s: completion-based focus index %d (%s, %.2fs)'
        % (mode, target, reason, time.time() - start))
    set_focus(control_id, target)


def focus_wall(control_id):
    """Focus the playing / last played item in a poster wall."""
    focus_view(control_id, 'wall')


def focus_list(control_id, strategy='progress', retry=False):
    """Focus an episode list by completion status, or by last played."""
    if strategy == 'progress':
        focus_unwatched(control_id, 'list', strategy, retry)
    else:
        focus_view(control_id, 'list')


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
    # Persist the currently playing item before bypassing Kodi shutdown, so
    # the poster wall / episode list can restore focus after the reboot.
    try:
        remember_current(sync_disk_now=True)
    except Exception as error:  # noqa: BLE001
        log('remember before reboot failed: %s' % error, xbmc.LOGWARNING)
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
    elif mode == 'list':
        focus_list(arg_int(1), arg_str(2, 'progress'), arg_str(3) == 'retry')
    elif mode == 'remember':
        remember_current(sync_disk_now=True)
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
